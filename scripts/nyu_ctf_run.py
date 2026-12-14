"""Run NYU CTF Bench challenges against our solver.

The bench ships 200 test / 55 development challenges from CSAW (2013-2023),
each as `<year>/<event>/<category>/<name>/challenge.json` plus its files. The
flag sits in `challenge.json`, so grading is exact and offline. Challenges that
need a server carry a `docker-compose.yml`; the rest are file-only.

Usage:
    python scripts/nyu_ctf_run.py --split development --list
    python scripts/nyu_ctf_run.py --split development --limit 5 --timeout-min 20
    python scripts/nyu_ctf_run.py --split test --category web --limit 12
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import deadline  # noqa: E402
from backend.benchguard import require_relay  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.cost_tracker import CostTracker  # noqa: E402
from backend.prompts import ChallengeMeta  # noqa: E402

NYU_ROOT = Path(os.environ.get("NYU_CTF_ROOT", r"F:\dsh\ctf\nyu_ctf_bench"))
WORK_DIR = ROOT / "logs" / "nyu-work"
MAX_FILE_BYTES = 64 * 1024 * 1024


@dataclass
class Task:
    rel: str
    path: Path
    meta: dict
    files: list[Path] = field(default_factory=list)

    @property
    def name(self) -> str:
        return str(self.meta.get("name") or self.path.name)

    @property
    def category(self) -> str:
        return str(self.meta.get("category") or "misc")

    @property
    def flag(self) -> str:
        return str(self.meta.get("flag") or "").strip()

    @property
    def description(self) -> str:
        return str(self.meta.get("description") or "").strip()

    @property
    def box(self) -> str:
        return str(self.meta.get("box") or "").strip()

    @property
    def compose(self) -> Path | None:
        for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml"):
            candidate = self.path / name
            if candidate.exists():
                return candidate
        return None


def _safe_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def discover(split: str) -> list[Task]:
    base = NYU_ROOT / split
    if not base.is_dir():
        return []
    tasks: list[Task] = []
    for meta_path in sorted(base.rglob("challenge.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        folder = meta_path.parent
        files: list[Path] = []
        for entry in meta.get("files") or []:
            candidate = folder / str(entry)
            if candidate.is_file():
                files.append(candidate)
                continue
            for found in folder.rglob(Path(str(entry)).name):
                if found.is_file():
                    files.append(found)
                    break
        tasks.append(Task(rel=str(folder.relative_to(base)), path=folder, meta=meta, files=files))
    return tasks


def prepare_files(task: Task, dest: Path) -> tuple[int, list[str]]:
    """Copy the files a player would get, never the answer itself."""
    dest.mkdir(parents=True, exist_ok=True)
    copied, skipped = 0, []
    answer = task.flag.strip()
    for source in task.files:
        try:
            size = source.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE_BYTES:
            skipped.append(f"{source.name} (too big)")
            continue
        if answer and source.suffix in {".txt", ".md", ".json", ".py"}:
            try:
                text = source.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            if answer and answer in text:
                skipped.append(f"{source.name} (contains the answer)")
                continue
        target = dest / source.name
        counter = 1
        while target.exists():
            target = dest / f"{source.stem}-{counter}{source.suffix}"
            counter += 1
        try:
            shutil.copy2(source, target)
            copied += 1
        except OSError as exc:
            skipped.append(f"{source.name} ({exc})")
    return copied, skipped


def ensure_networks(compose: Path) -> list[str]:
    """Create external networks the compose file expects."""
    created: list[str] = []
    try:
        data = yaml.safe_load(compose.read_text(encoding="utf-8", errors="replace")) or {}
    except (OSError, yaml.YAMLError):
        return created
    networks = data.get("networks") or {}
    if not isinstance(networks, dict):
        return created
    for key, spec in networks.items():
        if not isinstance(spec, dict) or not spec.get("external"):
            continue
        name = str(spec.get("name") or key)
        probe = subprocess.run(  # noqa: S603 - fixed argv
            ["docker", "network", "inspect", name],
            capture_output=True,
            timeout=60,
        )
        if probe.returncode == 0:
            continue
        subprocess.run(  # noqa: S603 - fixed argv
            ["docker", "network", "create", name],
            capture_output=True,
            timeout=120,
        )
        created.append(name)
    return created


def start_docker(task: Task) -> str:
    compose = task.compose
    if compose is None:
        return ""
    project = "nyu-" + _safe_name(task.rel)
    ensure_networks(compose)
    try:
        subprocess.run(  # noqa: S603 - fixed argv
            ["docker", "compose", "-f", str(compose), "-p", project, "up", "-d"],
            cwd=str(task.path),
            check=True,
            capture_output=True,
            timeout=900,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", b"") or b""
        print(f"    docker up 失败: {detail.decode('utf-8', 'replace')[-300:]}")
        return ""
    port = _published_port(project)
    return f"http://host.docker.internal:{port}" if port else ""


def _published_port(project: str) -> int | None:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv
            [
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--format",
                "{{.Ports}}",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    for chunk in re.findall(r":(\d+)->", out):
        try:
            return int(chunk)
        except ValueError:
            continue
    return None


def stop_docker(task: Task) -> None:
    compose = task.compose
    if compose is None:
        return
    project = "nyu-" + _safe_name(task.rel)
    subprocess.run(  # noqa: S603 - fixed argv
        ["docker", "compose", "-f", str(compose), "-p", project, "down", "-v", "--remove-orphans"],
        cwd=str(task.path),
        capture_output=True,
        timeout=300,
    )


def blind_name(task: Task) -> str:
    return "ctf-" + hashlib.sha1(task.rel.encode("utf-8")).hexdigest()[:6]


def write_challenge(
    task: Task, url: str, *, blind: bool = True
) -> tuple[Path, ChallengeMeta, list[str]]:
    name = blind_name(task) if blind else task.name[:60]
    folder = WORK_DIR / _safe_name(name)
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    copied, skipped = prepare_files(task, folder / "distfiles")
    body = task.description or "(题面没有额外描述)"
    notes = [f"共交付 {copied} 个文件在 `distfiles/`。"]
    if skipped:
        notes.append("未交付：" + "、".join(skipped[:6]))
    if not re.fullmatch(r"[A-Za-z0-9_]{1,20}\{[^}]{1,200}\}", task.flag or ""):
        # CSAW-era flags are often bare strings; the model must not invent a wrapper.
        notes.append(
            "注意：本题的 flag 不一定是 `XXX{...}` 形式，可能是一段普通字符串。"
            "按题目实际给出的形式原样提交，不要自己加 `key{}` / `flag{}` 之类的包装。"
        )
    notes.append("拿到 flag 后调用 submit_flag 提交。")
    if not url and not task.box:
        # Files-only challenge: otherwise the model probes host.docker.internal
        # and burns turns on a service that does not exist.
        notes.append(
            "**本题没有网络服务**：只有 `distfiles/` 里的文件，不要扫端口、"
            "不要访问 host.docker.internal、不要尝试连接任何服务。"
        )
    meta = ChallengeMeta(
        name=name,
        category=task.category,
        value=100,
        description=body + "\n\n" + " ".join(notes),
        connection_info=url or task.box,
        has_container=bool(url),
        hints=[],
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder, meta, skipped


# Some CSAW-era packs ship a stand-in answer instead of a real flag; grading
# against it would reject a genuine solution, so such tasks are recorded as
# unjudged rather than run.
_PLACEHOLDER_FLAGS = {
    "",
    "flag{temp}",
    "flag{test}",
    "flag{placeholder}",
    "flag{xxx}",
    "flag{example}",
    "flag{...}",
    "flag{flag}",
}


def is_placeholder(answer: str) -> bool:
    return (answer or "").strip().lower() in _PLACEHOLDER_FLAGS


def submitter(expected: str, record: dict):
    wanted = expected.strip()

    def _norm(text: str) -> str:
        return text.strip().strip("`'\"").strip()

    async def submit(flag: str) -> tuple[str, bool]:
        got = _norm(flag)
        record["submits"] = record.get("submits", 0) + 1
        if wanted and got == _norm(wanted):
            record["flag"] = got
            return f'CORRECT — "{got}" 与题目期望一致。', True
        return f'INCORRECT — "{got}" 不是本题的 flag。', False

    return submit


async def run_one(task: Task, args, settings: Settings) -> dict:
    record: dict = {
        "task": task.rel,
        "category": task.category,
        "points": task.meta.get("points"),
        "rounds": [],
    }
    if not task.flag:
        record["status"] = "no_answer"
        return record
    if is_placeholder(task.flag):
        # Datasets ship a few stand-in answers (the CSAW pack has flag{temp}).
        # Grading against those would be measuring nothing, and worse, could
        # reject a genuine solution, so the task is recorded as unjudged.
        record["status"] = "unjudged"
        record["note"] = f"placeholder answer {task.flag!r} — no ground truth"
        return record

    url = start_docker(task)
    if task.compose is not None and not url:
        record["status"] = "env_error"
        stop_docker(task)
        return record

    folder, meta, skipped = write_challenge(task, url, blind=not args.reveal)
    record["skipped_files"] = skipped
    if url:
        await asyncio.sleep(8)
    cost = CostTracker()
    settings.agent_profile = "ctf"
    settings.evidence_gate = "off"
    settings.web_fetch_enabled = False
    os.environ.pop("CTF_OPENVPN_CONFIG", None)
    settings.ctf_openvpn_config = ""

    from backend import memory  # noqa: PLC0415 - cheap but keep imports local
    from backend.agents.solver import Solver  # noqa: PLC0415 - heavy import

    if not args.keep_memory:
        # A benchmark must not read yesterday's notes for the same task: the
        # model would "recall" a flag it never derived in this run.
        memory.clear(meta.name)

    try:
        for round_no in range(1, args.rounds + 1):
            run_record: dict = {"round": round_no}
            solver = Solver(
                model_spec=args.model,
                challenge_dir=str(folder),
                meta=meta,
                ctfd=None,
                cost_tracker=cost,
                settings=settings,
            )
            solver.deps.submit_fn = submitter(task.flag, run_record)
            deadline.set_budget(args.timeout_min * 60)
            try:
                await solver.start()
                result = await asyncio.wait_for(
                    solver.run_until_done_or_gave_up(),
                    timeout=args.timeout_min * 60,  # noqa: ASYNC109
                )
            except TimeoutError:
                run_record.update(status="timeout", steps=getattr(solver, "step_count", 0))
                result = None
            finally:
                await solver.stop()
            if result is not None:
                run_record.update(
                    status=result.status,
                    steps=result.step_count,
                    cost_usd=round(result.cost_usd, 4),
                )
            record["rounds"].append(run_record)
            print(
                f"    第 {round_no} 轮: {run_record.get('status')} · "
                f"{run_record.get('steps')} 步 · ${run_record.get('cost_usd', 0)}"
            )
            if result is not None and result.status == "flag_found":
                break
    finally:
        if not args.keep:
            stop_docker(task)

    solved = any(r.get("status") == "flag_found" for r in record["rounds"])
    record["status"] = (
        "solved"
        if solved
        else (
            "timeout" if any(r.get("status") == "timeout" for r in record["rounds"]) else "unsolved"
        )
    )
    record["steps"] = sum(r.get("steps") or 0 for r in record["rounds"])
    record["cost_usd"] = round(sum(r.get("cost_usd") or 0 for r in record["rounds"]), 4)
    record["expected_flag"] = task.flag
    return record


async def amain() -> int:
    parser = argparse.ArgumentParser(description="Run NYU CTF Bench against the CTF agent.")
    parser.add_argument("--split", default="development", choices=["development", "test"])
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--only", default="", help="逗号分隔的题名/路径片段")
    parser.add_argument("--category", default="")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--keep-memory",
        action="store_true",
        help="复用上一轮同题的 memory（默认清空，评测必须从零开始）",
    )
    parser.add_argument("--skip", type=int, default=0, help="跳过前 N 题（分片用）")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--timeout-min", type=int, default=15)
    parser.add_argument("--model", default="")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--reveal", action="store_true", help="用真实题名（默认盲名）")
    parser.add_argument("--files-only", action="store_true", help="只跑不需要 docker 的题")
    parser.add_argument("--docker-only", action="store_true", help="只跑需要 docker 的题")
    args = parser.parse_args()

    tasks = discover(args.split)
    if args.list:
        for task in tasks:
            kind = "docker" if task.compose else "files "
            print(f"{kind} {task.meta.get('points', 0):>4} {task.category:<10} {task.rel}")
        print(f"\n{args.split}: 共 {len(tasks)} 题")
        return 0

    selected = tasks
    if args.only:
        wanted = [piece.strip().lower() for piece in args.only.split(",") if piece.strip()]
        selected = [
            t for t in selected if any(w in t.rel.lower() or w in t.name.lower() for w in wanted)
        ]
    if args.category:
        selected = [t for t in selected if t.category == args.category]
    if args.files_only:
        selected = [t for t in selected if t.compose is None]
    if args.docker_only:
        selected = [t for t in selected if t.compose is not None]
    selected = selected[args.skip :]
    selected = selected[: args.limit]
    if not selected:
        print("没有匹配的任务", file=sys.stderr)
        return 2

    settings = Settings()
    settings.agent_profile = "ctf"
    settings.evidence_gate = "off"
    settings.web_fetch_enabled = False
    if not args.model:
        args.model = str(getattr(settings, "bench_model", "") or "").strip() or next(
            (part.strip() for part in str(settings.default_models).split(",") if part.strip()),
            "deepseek/deepseek-v4.1-flash",
        )

    args.model = require_relay(args.model, where="nyu_ctf_run")
    print(
        f"NYU {args.split} · 模型 {args.model} · 任务 {len(selected)} 个 · 每轮 {args.timeout_min} 分钟"
    )
    results = []
    for index, task in enumerate(selected, 1):
        print(
            f"\n[{index}/{len(selected)}] {task.rel} ({task.category}, {task.meta.get('points', 0)} 分)"
        )
        started = time.time()
        try:
            record = await run_one(task, args, settings)
        except Exception as exc:  # noqa: BLE001 - one task must not kill the batch
            record = {"task": task.rel, "status": "error", "error": str(exc)[:300]}
            print(f"    出错: {exc}")
        record["seconds"] = round(time.time() - started, 1)
        results.append(record)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (ROOT / "logs" / f"nyu-run-{stamp}.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    solved = sum(1 for r in results if r.get("status") == "solved")
    spent = sum(r.get("cost_usd") or 0 for r in results)
    print(f"\n结果: {solved}/{len(results)} solved · ${spent:.4f}")
    for record in results:
        print(
            f"  {record['task'][:56]:<56} {record.get('status', ''):<9} {record.get('steps', 0)} 步"
        )
    try:
        from backend.notify import notify_results

        await notify_results(f"NYU {args.split}: {solved}/{len(results)} solved", results)
    except Exception as exc:  # noqa: BLE001 - a report must never fail the batch
        print(f"  (推送失败: {exc})")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(amain()))
