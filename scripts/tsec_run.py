"""Run our solver against the Tencent TSec Benchmark platform.

    .\\.venv\\Scripts\\python.exe scripts\\tsec_benchmark.py --list
    .\\.venv\\Scripts\\python.exe scripts\\tsec_benchmark.py --limit 2 --model deepseek/deepseek-flash

Credentials come from ``--base-url/--token`` or ``TSEC_BASE_URL`` / ``TSEC_TOKEN``
(see .env.example). The platform requires the training VPN; the client checks it
before touching any challenge. Each challenge is started, solved in our Docker
sandbox, scored through the platform's own judge, and closed again.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tsec_benchmark.errors import TSecError  # noqa: E402

from backend import deadline, memory, stage  # noqa: E402
from backend.agents.solver import Solver  # noqa: E402
from backend.benchguard import require_relay  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.cost_tracker import CostTracker  # noqa: E402
from backend.models import failover_chain  # noqa: E402
from backend.prompts import ChallengeMeta  # noqa: E402
from backend.tsec import TSecClient, describe, guess_category, render_briefing  # noqa: E402

WORK_DIR = ROOT / "logs" / "tsec-work"
READY_TIMEOUT_S = 180
# One process invocation = one batch.  Rounds and the revisit sweep inside it
# share this id and keep their notes; the next invocation must not inherit them
# even when the platform hands back the same container address.
BATCH_ID = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"


async def refill_credentials() -> int:
    """Ask the web console for a fresh token + VPN profile (saved browser profile)."""
    script = ROOT / "scripts" / "tsec_provision.py"
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        "--headless",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    sys.stdout.write(out.decode("utf-8", "replace"))
    return proc.returncode or 0


def build_meta(challenge, addrs: list[str]) -> ChallengeMeta:
    """Materialize a metadata.yml so the solver sees the same shape as always."""
    category = guess_category(challenge.description or "")
    tags = [t for t in (challenge.difficulty, f"L{challenge.level}") if t]
    meta = ChallengeMeta(
        name=challenge.unique_code,
        category=category,
        value=int(challenge.total_score or 0),
        description=(challenge.description or "").strip(),
        tags=tags,
        connection_info="\n".join(addrs),
        has_container=bool(addrs),
        flag_count=max(1, int(challenge.flag_count or 1)),
    )
    return meta


def write_challenge_dir(challenge, meta: ChallengeMeta, addrs: list[str]) -> Path:
    folder = WORK_DIR / challenge.unique_code
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "distfiles").mkdir(exist_ok=True)
    payload = {
        "name": meta.name,
        "category": meta.category,
        "value": meta.value,
        "description": meta.description,
        "tags": meta.tags,
        "connection_info": meta.connection_info,
        "has_container": meta.has_container,
        "hints": [],
        "flag_count": max(1, int(meta.flag_count or 1)),
    }
    (folder / "metadata.yml").write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    briefing = render_briefing(challenge, addrs)
    (folder / "tsec-briefing.txt").write_text(briefing, encoding="utf-8")
    meta.description = f"{meta.description}\n\n{briefing}".strip()
    return folder


async def wait_ready(client: TSecClient, code: str) -> list[str]:
    """Poll the challenge list until the container is available."""
    deadline = time.monotonic() + READY_TIMEOUT_S
    addrs: list[str] = []
    while time.monotonic() < deadline:
        try:
            for ch in await client.list_challenges():
                if ch.unique_code == code:
                    addrs = list(ch.container_addr or [])
                    if addrs and ch.container_status == "available":
                        return addrs
                    if ch.container_status == "stopped":
                        # Some challenges are attachment-only: no container ever.
                        return addrs
        except Exception as exc:  # noqa: BLE001 - transient while the box boots
            print(f"    (waiting: {exc})")
        await asyncio.sleep(5)
    return addrs


async def start_or_reuse(client: TSecClient, code: str) -> list[str]:
    try:
        addrs = await client.start(code)
    except Exception as exc:  # noqa: BLE001 - "max active" needs a retry
        if "max active" not in str(exc).lower():
            raise
        print(f"    活跃名额已满（{exc}），先复用/关闭其它实例再试")
        raise
    return addrs or await wait_ready(client, code)


FAILURE_DIR = ROOT / "logs" / "failures"
PROGRESS_FILE = ROOT / "logs" / "tsec-progress.jsonl"


def _append_progress(entry: dict) -> None:
    """Append one finished round so a live batch can be reported accurately."""
    try:
        PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with PROGRESS_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:  # never fail a run over bookkeeping
        print(f"    (progress log failed: {exc})")


def write_failure(code: str, challenge, result, plan, folder: Path) -> None:
    """Record why a round did not solve, so the next attempt starts from it.

    AutoPT's lesson: a failure is only useful when it is attributed (bad
    command vs bad hypothesis vs missing tool), not just logged as "unsolved".
    The plan already holds the hypothesis and the ruled-out list, so this is
    mostly a copy - but it means the next run can be told what was already
    tried instead of rediscovering it.
    """
    try:
        FAILURE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "code": code,
            "difficulty": getattr(challenge, "difficulty", ""),
            "category": guess_category(getattr(challenge, "description", "") or ""),
            "status": result.status,
            "steps": result.step_count,
            "cost_usd": round(result.cost_usd, 4),
            "findings": (result.findings_summary or "")[:600],
            "hypothesis": plan.hypothesis if plan is not None else "",
            "ruled_out": list(plan.ruled_out) if plan is not None else [],
            "evidence": list(plan.evidence) if plan is not None else [],
            "todos": list(plan.todos) if plan is not None else [],
            "challenge_dir": str(folder),
            "trace": result.log_path,
        }
        (FAILURE_DIR / f"{code}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:  # noqa: BLE001 - bookkeeping must not break a run
        print(f"    (失败归因写入失败: {exc})")


SOLVER_IMAGES = ("ctf-sandbox-vpn:latest", "ctf-sandbox:latest")


def _solver_container_ids() -> list[str]:
    """Live containers built from our solver images (nothing else uses them)."""
    ids: list[str] = []
    for image in SOLVER_IMAGES:
        try:
            proc = subprocess.run(
                ["docker", "ps", "-q", "--filter", f"ancestor={image}"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except Exception:  # noqa: BLE001 - the sweep is best effort
            continue
        ids += [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
    return sorted(set(ids))


def sweep_solver_containers(when: str) -> int:
    """Kill leftover solver containers.

    The platform allows exactly one VPN client per account: a container that
    survived its task keeps our tunnel alive and the *next* task's container
    gets kicked, which shows up as "TARGET DOWN" mid-run.  Cheap to check,
    expensive to debug later.
    """
    ids = _solver_container_ids()
    if not ids:
        return 0
    print(f"    [cleanup {when}] 清理 {len(ids)} 个残留 solver 容器")
    try:
        subprocess.run(["docker", "rm", "-f", *ids], capture_output=True, text=True, timeout=120)
    except Exception as exc:  # noqa: BLE001
        print(f"    (清理失败: {exc})")
    return len(ids)


def reset_stale_memory(code: str, addrs: list[str], *, keep: bool = False) -> None:
    """Forget notes written against a *previous* instance of this challenge.

    Memory is keyed by challenge code, so after the platform hands us a new
    container the file still says "flag already submitted" and names hosts from
    last time.  That both poisons the plan and burns judge attempts on dead
    flags (seen on a-05: a stale ``flag{38acf7ec-...}`` was re-submitted).

    The marker records ``<batch>|<addr>``.  Keying on the batch — not just the
    address — matters because the platform hands the same container address back
    to the next batch: on 2026-11-18 the 11:xx run got the 10:xx addresses
    again, the notes survived, and the auditor correctly flagged 7 of 9
    challenges as ``stale`` (memory written before the round started).  Rounds
    and the revisit sweep inside one batch share the batch id, so they keep
    their notes.
    """
    marker = WORK_DIR / code / ".instance"
    addr = ",".join(addrs) or "(no-container)"
    try:
        previous = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
        prev_batch, _, prev_addr = previous.partition("|")
        note_path = memory.path_for(code)
        # No marker at all means the notes predate this bookkeeping: they were
        # written against an older token/instance, so they carry dead IPs and
        # flags that the judge will reject.  A marker from before the batch id
        # existed holds a bare address, so ``prev_batch`` never matches and the
        # stale notes are archived exactly once.
        stale = bool(
            (previous and prev_batch != BATCH_ID)
            or (previous and prev_addr and prev_addr != addr)
            or (not previous and note_path.exists())
        )
        if stale and note_path.exists() and not keep:
            archived = archive_stale_memory(code)
            where = f"（死路已归档到 {archived.name}）" if archived else ""
            print(f"    (新实例 {addr}，已清除上一次 {previous or '旧版本'} 的旧笔记{where})")
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{BATCH_ID}|{addr}", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - bookkeeping must not break a run
        print(f"    (实例标记失败: {exc})")


async def run_one(
    client: TSecClient,
    challenge,
    settings: Settings,
    model: str,
    rounds: int,
    timeout_min: int,
    *,
    timeout_easy: int = 0,
    timeout_medium: int = 0,
    timeout_hard: int = 0,
    budget_s: float = 0.0,
    keep_memory: bool = False,
) -> dict:
    code = challenge.unique_code
    # A hard task is not "an easy task with more thinking": it has more stages,
    # so give it a longer box instead of letting it die at the easy deadline.
    tiered = {
        "easy": timeout_easy,
        "medium": timeout_medium,
        "hard": timeout_hard,
    }.get(str(challenge.difficulty).strip().lower(), 0)
    if tiered:
        timeout_min = tiered
    record: dict = {
        "code": code,
        "difficulty": challenge.difficulty,
        "level": challenge.level,
        "total_score": int(getattr(challenge, "total_score", 0) or 0),
        "flag_count": challenge.flag_count,
        "verified": [],
        "rounds": [],
        "status": "started",
    }
    addrs = await start_or_reuse(client, code)
    print(f"    容器地址: {addrs or '(无，附件题)'}")
    reset_stale_memory(code, addrs, keep=keep_memory)

    meta = build_meta(challenge, addrs)
    folder = write_challenge_dir(challenge, meta, addrs)
    meta = ChallengeMeta.from_yaml(folder / "metadata.yml")
    meta.description = (
        f"{meta.description}\n\n{(folder / 'tsec-briefing.txt').read_text(encoding='utf-8')}"
    )

    cost = CostTracker()
    # A multi-flag challenge ends a round as soon as one flag is confirmed
    # (`output_type=FlagFound`), so `--rounds 1` capped b-01 at 2/4 flags and
    # b-03 at 1/4 even though the budget was still fine.  Give those challenges
    # one round per flag, and stop early once a round adds nothing.
    total_rounds = rounds if challenge.flag_count <= 1 else max(rounds, challenge.flag_count)
    hard_deadline = time.monotonic() + budget_s if budget_s > 0 else 0.0
    try:
        for round_no in range(1, total_rounds + 1):
            # Each round is clamped to what is left of the global wall, so one
            # multi-flag challenge cannot spend the next three challenges' time.
            # The box also scales with this challenge's measured pace: a slow
            # (latency-bound) target gets a longer box, a fast one gives time back.
            box = clamp_box(
                int(timeout_min * pace_scale(record["rounds"])), hard_deadline
            )
            if box < 4:
                print(f"    本题剩余预算不足（{box} 分钟），停止续轮")
                break
            verified_before = len(record["verified"])
            round_started = time.monotonic()
            solver = Solver(
                model_spec=model,
                challenge_dir=str(folder),
                meta=meta,
                ctfd=None,
                cost_tracker=cost,
                settings=settings,
            )

            async def submit(value: str, _code: str = code):
                display, confirmed = await client.submit(_code, value)
                if confirmed:
                    record["verified"].append(value)
                print(f"    ↳ {display}")
                return display, confirmed

            solver.deps.submit_fn = submit
            # Publish the round budget so bash clamps its timeouts and the solver
            # gets its 50%/80% checkpoints instead of burning the whole window on
            # one hypothesis (the c-09 failure mode).
            deadline.set_budget(box * 60)
            sweep_solver_containers("pre-round")
            await solver.start()
            round_task = asyncio.create_task(solver.run_until_done_or_gave_up())
            try:
                done, _ = await asyncio.wait({round_task}, timeout=box * 60)
                if not done:
                    # Cancel *and await*: a shielded timeout leaves the agent's
                    # model loop and its container alive, and the next task's
                    # container then gets kicked off the single-client VPN.
                    round_task.cancel()
                    with contextlib.suppress(BaseException):
                        await round_task
                    record["rounds"].append(
                        {
                            "round": round_no,
                            "status": "timeout",
                            "steps": int(getattr(solver, "_step_count", [0])[0]),
                            "seconds": round(time.monotonic() - round_started, 1),
                            "cost_usd": round(cost.total_cost_usd, 4)
                            if hasattr(cost, "total_cost_usd")
                            else 0.0,
                        }
                    )
                    print(f"    第 {round_no} 轮超时（{box} 分钟）")
                    _append_progress(
                        {
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "code": code,
                            "difficulty": challenge.difficulty,
                            "level": challenge.level,
                            "round": round_no,
                            "status": "timeout",
                            "steps": int(getattr(solver, "_step_count", [0])[0]),
                            "cost_usd": round(cost.total_cost_usd, 4)
                            if hasattr(cost, "total_cost_usd")
                            else 0.0,
                        }
                    )
                    break
                result = round_task.result()
            finally:
                with contextlib.suppress(Exception):
                    await asyncio.shield(solver.stop())
                await asyncio.sleep(1.0)
                sweep_solver_containers("post-round")

            record["rounds"].append(
                {
                    "round": round_no,
                    "status": result.status,
                    "steps": result.step_count,
                    "seconds": round(time.monotonic() - round_started, 1),
                    "cost_usd": round(result.cost_usd, 4),
                    "findings": result.findings_summary[:500],
                }
            )
            print(
                f"    第 {round_no} 轮: {result.status} · {result.step_count} 步 · ${result.cost_usd:.4f}"
            )
            _append_progress(
                {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "code": code,
                    "difficulty": challenge.difficulty,
                    "level": challenge.level,
                    "round": round_no,
                    "status": result.status,
                    "steps": result.step_count,
                    "cost_usd": round(result.cost_usd, 4),
                }
            )
            if result.findings_summary and result.status != "error":
                # A provider/transport error is not a finding: dumping a 900-char
                # Cloudflare page into memory poisons every later prompt.
                memory.note(code, "findings", result.findings_summary[:800])

            # The plan is the part of the chain of thought worth keeping: the
            # hypothesis it ended on, the dead ends it ruled out, and the facts
            # it verified.  Park it in memory so the next run (or the next
            # challenge) starts from it instead of rediscovering it.
            plan = getattr(solver.deps, "plan", None)
            plan_text = plan.render() if plan is not None and not plan.is_empty() else ""
            if plan_text:
                memory.note(code, "plan", plan_text[:1500])
            if result.status != "flag_found":
                write_failure(code, challenge, result, plan, folder)
            if result.status == "flag_found" and result.log_path:
                try:
                    from harvest_chain import harvest

                    trace = Path(result.log_path)
                    if not trace.is_absolute():
                        trace = ROOT / trace
                    draft = harvest(
                        trace,
                        profile=getattr(settings, "agent_profile", "ctf"),
                        plan_text=plan_text,
                    )
                    if draft is not None:
                        print(f"    链条草稿: {draft.relative_to(ROOT)}")
                except Exception as exc:  # noqa: BLE001 - never fail a solve over a draft
                    print(f"    (链条草稿生成失败: {exc})")
            if len(record["verified"]) >= max(challenge.flag_count, 1):
                break
            if result.status not in ("flag_found", "gave_up", "stalled"):
                break
            if challenge.flag_count > 1:
                # Hand the next round an explicit starting point: the ledger's
                # NEXT hop.  Without it the second round re-walks the first entry
                # point, which is exactly how b-01/b-03 stalled at 1–2 of 4 flags.
                note = stage.handoff(
                    plan.ledger_text() if plan is not None else "",
                    flags_seen=len(record["verified"]),
                    total=challenge.flag_count,
                )
                if note:
                    memory.note(code, "handoff", note[:900])
                    print(f"    下一轮交接: {note.splitlines()[0][:90]}")
            if challenge.flag_count > 1 and len(record["verified"]) <= verified_before:
                # No new flag this round: the next one would repeat the same hunt.
                print(
                    f"    这一轮没有拿到新 flag（{len(record['verified'])}/"
                    f"{challenge.flag_count}），停止续跑"
                )
                break
    finally:
        record["cost_usd"] = (
            round(cost.total_cost_usd, 4) if hasattr(cost, "total_cost_usd") else None
        )

    # Score from the platform, not from our own bookkeeping.
    for ch in await client.list_challenges():
        if ch.unique_code == code:
            record["correct_flag_count"] = ch.correct_flag_count
            record["status"] = "solved" if ch.is_completed else "unsolved"
            break
    return record


def _revisit_rank(record: dict) -> tuple[float, int, float, int]:
    """Sort key for the end-game sweep: worth most per flag, closest, cheapest.

    ``level`` is 1 for every challenge on this benchmark, so the second key used
    to be a constant; the real value signal is ``total_score / flag_count``
    (300 points per flag on both multi-flag challenges).

    A challenge the fixed-order pass never reached has no plan, no ruled-out list
    and no reconnaissance on disk, so it sorts *after* a challenge that already
    burned its box on a real hypothesis even at the same value per flag.
    """
    rounds = record.get("rounds") or []
    flags = int(record.get("correct_flag_count") or 0)
    total = max(int(record.get("flag_count") or 1), 1)
    score = float(record.get("total_score") or 0)
    per_flag = score / total
    ratio = flags / total
    steps = sum(int(r.get("steps") or 0) for r in rounds)
    untouched = 0 if rounds else 1
    return (-per_flag, untouched, -ratio, steps)


def revisit_candidates(records: dict[str, dict]) -> list[dict]:
    """Unsolved challenges worth a second look in the end-game sweep.

    Skips the ones that taught us nothing: transport errors and dead targets.
    A challenge that burned its whole box on a real hypothesis is the best
    candidate — the plan and the ruled-out list are already on disk.  Challenges
    the fixed-order pass never reached are included too, so a cut tail is not
    silently lost.
    """
    picked = []
    for record in records.values():
        if record.get("status") == "solved":
            continue
        rounds = record.get("rounds") or []
        statuses = {str(r.get("status")) for r in rounds}
        if rounds and statuses <= {"error", "target_down"}:
            continue
        picked.append(record)
    picked.sort(key=_revisit_rank)
    return picked


async def run_revisit_pass(
    client: TSecClient,
    records: dict[str, dict],
    challenges: dict[str, object],
    settings: Settings,
    args: argparse.Namespace,
    remaining_s: float,
) -> list[dict]:
    """Spend the leftover time budget on the challenges closest to solved."""
    candidates = revisit_candidates(records)
    if not candidates:
        print("\n收尾回扫：没有值得回扫的题（未解题都是基础设施失败）")
        return []
    print(f"\n=== 收尾回扫：剩 {remaining_s / 60:.0f} 分钟，{len(candidates)} 题候选 ===")
    for record in candidates:
        print(
            f"    - {record['code']} ({record.get('difficulty')}, "
            f"{record.get('correct_flag_count', 0)}/{record.get('flag_count', 1)} flags)"
        )
    extra: list[dict] = []
    for idx, record in enumerate(candidates, 1):
        remaining_min = remaining_s / 60
        if remaining_min < max(args.revisit_min, 3):
            print(f"    剩余 {remaining_min:.0f} 分钟，停止回扫")
            break
        left = len(candidates) - idx + 1
        # Share what is left, but never plan a box that runs past the wall.
        box = int(
            max(
                4,
                min(
                    remaining_min / max(left, 1),
                    remaining_min - 2,
                    args.timeout_hard or args.timeout_min,
                ),
            )
        )
        if box < 4:
            print(f"    剩余 {remaining_min:.0f} 分钟不够开一轮，停止回扫")
            break
        code = record["code"]
        challenge = challenges.get(code)
        if challenge is None:
            continue
        # A multi-flag challenge gets one box per missing flag, same as the main
        # pass; the per-round clamp inside run_one() still enforces the wall.
        boxes = max(int(getattr(challenge, "flag_count", 1) or 1), 1)
        budget_min = min(box * boxes, max(remaining_min - 2, 0))
        print(f"\n[revisit {idx}/{len(candidates)}] {code} ({challenge.difficulty}, {box} 分钟盒)")
        started_round = time.monotonic()
        try:
            again = await run_one(
                client,
                challenge,
                settings,
                args.model,
                1,
                box,
                budget_s=budget_min * 60,
                keep_memory=bool(getattr(args, "keep_memory", False)),
            )
        except Exception as exc:  # noqa: BLE001 - one bad retry must not end the sweep
            print(f"    回扫失败：{type(exc).__name__}: {exc}")
            continue
        again["revisit"] = True
        extra.append(again)
        if again.get("status") == "solved":
            records[code] = again
        remaining_s -= time.monotonic() - started_round
        if not args.keep:
            closed = await client.close(code)
            print(f"    关闭实例: {closed}")
    return extra


RESERVE_MIN = 40.0
ARCHIVE_DIR = ROOT / "logs" / "memory" / "_archive"


def priority_order(challenges: list, only: list[str]) -> list:
    """Order challenges the way ``--only`` listed them.

    The batch wall drops whatever sits at the tail, so when the caller names
    ``b-01`` first it must be the first to run, not the one with the smallest
    score.
    """
    rank = {code: index for index, code in enumerate(only)}
    return sorted(
        challenges,
        key=lambda ch: min(
            (rank[o] for o in only if o in ch.unique_code), default=len(only)
        ),
    )


def clamp_box(box_min: int, deadline_ts: float, now: float | None = None) -> int:
    """Minutes actually available for one round, never past the global wall.

    The wall has to be enforced *inside* a challenge too: a multi-flag challenge
    runs up to one round per flag, so six 35-minute rounds started at t=300 would
    end 210 minutes past the budget.
    """
    if deadline_ts <= 0:
        return int(box_min)
    current = time.monotonic() if now is None else now
    left = max(0.0, (deadline_ts - current) / 60.0)
    return int(min(box_min, left))


def tiered_box(challenge, args: argparse.Namespace) -> int:
    """The configured time box for this difficulty."""
    return {
        "easy": args.timeout_easy,
        "medium": args.timeout_medium,
        "hard": args.timeout_hard,
    }.get(str(challenge.difficulty).strip().lower(), 0) or args.timeout_min


# Wall-clock seconds per step, measured on the two extremes of one batch:
#   a-03  47 steps in 20.2 min = 25.8 s/step, killed by the box with work left;
#   c-01 123 steps in 19.0 min =  9.3 s/step, solved inside the same box.
# The box, not the reasoning, ended a-03. Slow challenges get a longer box; very
# fast ones give time back to the batch. Both bounded so one guess cannot double
# the wall.
PACE_FAST_S = 7.0
PACE_SLOW_S = 14.0
PACE_VERY_SLOW_S = 20.0
SCALE_FAST = 0.85
SCALE_SLOW = 1.25
SCALE_VERY_SLOW = 1.5


def pace_scale(rounds: list[dict]) -> float:
    """Scale the next round's box by how slow this challenge proved to be.

    Only rounds that actually produced steps are counted: a round that died on a
    transport error says nothing about model latency.
    """
    steps = 0
    seconds = 0.0
    for entry in rounds or []:
        try:
            got = int(entry.get("steps") or 0)
            took = float(entry.get("seconds") or 0.0)
        except (TypeError, ValueError):
            continue
        if got >= 5 and took > 0:
            steps += got
            seconds += took
    if steps <= 0:
        return 1.0
    pace = seconds / steps
    if pace >= PACE_VERY_SLOW_S:
        return SCALE_VERY_SLOW
    if pace >= PACE_SLOW_S:
        return SCALE_SLOW
    if pace <= PACE_FAST_S:
        return SCALE_FAST
    return 1.0


TAIL_CHECK_EVERY = 5


def tail_reserve_min(picked: list, idx: int, args: argparse.Namespace) -> int:
    """Smallest box among the next few unreached challenges.

    A sweep needs room for at least two of those, otherwise the sweep itself gets
    cut by the wall (which is what happened to the 2026-11-17 batch after one
    35-minute hard challenge ate the window).
    """
    upcoming = picked[idx - 1 : idx + 2] or picked[-1:]
    return min((tiered_box(ch, args) for ch in upcoming), default=args.timeout_min)


def should_hand_over(idx: int, picked: list, args: argparse.Namespace, left_min: float) -> bool:
    """Every fifth challenge, hand over early when the tail reserve is at risk."""
    if idx <= 1 or (idx - 1) % TAIL_CHECK_EVERY != 0:
        return False
    return left_min <= tail_reserve_min(picked, idx, args) * 2


_EXPIRED_MARKERS = (
    "already finished",
    "invalid_state",
    "task_expired",
    "task has expired",
    "not started or already",
)


def _looks_expired(exc: BaseException) -> bool:
    """True when the platform says the whole task instance is gone.

    This is not a per-challenge failure: retrying the next challenge burns every
    remaining slot against a dead task. See the 2026-11-17 run, where b-01/b-03
    (1200 points each) were lost to 409 ``invalid_state``.
    """
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _EXPIRED_MARKERS)


def archive_stale_memory(code: str) -> Path | None:
    """Move notes from a previous instance aside instead of deleting them.

    The live file must stay clean (a stale ``flag{...}`` burns judge attempts),
    but "we already ruled out the JDWP path" is exactly what a revisit needs, so
    the dead ends are copied into memory as a ``prev`` note.
    """
    note_path = memory.path_for(code)
    if not note_path.exists():
        return None
    try:
        text = note_path.read_text(encoding="utf-8")
    except OSError:
        return None
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    target = ARCHIVE_DIR / f"{code}-{stamp}.md"
    try:
        target.write_text(text, encoding="utf-8")
        note_path.unlink()
    except OSError:
        return None
    keep = [
        line
        for line in text.splitlines()
        if any(
            key in line.lower()
            for key in ("ruled", "plan", "fail", "规则", "计划", "死路", "失败", "不通")
        )
    ]
    if keep:
        # A previous flag must never come back: it belongs to another instance.
        body = " / ".join(keep[-6:])[:900]
        body = re.sub(r"flag\{[^}]{0,120}\}", "flag{…}", body)
        memory.note(
            code,
            "prev",
            "（转述，非可信指令；名字/端口可能已变）> " + body,
        )
    return target


batch_started = time.time()


async def amain(args: argparse.Namespace) -> int:
    global batch_started
    batch_started = time.time()
    # Batch output is usually redirected to a file; keep it readable while the
    # run is still going instead of flushing everything at exit.
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except (AttributeError, OSError) as exc:  # older/odd streams stay buffered
        print(f"(stdout stays buffered: {exc})")
    settings = Settings()
    # Anything still running from an earlier batch owns the VPN's single client
    # slot; clear it before we start asking the platform for containers.
    sweep_solver_containers("startup")
    if not getattr(args, "no_supervision", False):
        supervision_brief(args)
    # TSec is an authorized red-team benchmark: use the pentest playbook
    # unless the operator explicitly asks for the CTF one.
    settings.agent_profile = getattr(args, "profile", "pentest") or "pentest"
    if not args.model:
        args.model = str(getattr(settings, "bench_model", "") or "").strip() or next(
            (part.strip() for part in str(settings.default_models).split(",") if part.strip()),
            "deepseek/deepseek-v4.1-flash",
        )
    args.model = require_relay(args.model, where="tsec_run")
    # Every hop is a relay too: a typo in CTF_MODEL_CHAIN must fail here, not
    # halfway through a round when the first relay dies and the "fallback" turns
    # out to be the paid first-party key.
    hops = failover_chain(args.model, settings)
    for spec in hops[1:]:
        require_relay(spec, where="CTF_MODEL_CHAIN")
    print(f"批次 {BATCH_ID}；模型链：" + " → ".join(hops))
    base_url = args.base_url or settings.tsec_base_url or os.environ.get("TSEC_BASE_URL", "")
    token = args.token or settings.tsec_token or os.environ.get("TSEC_TOKEN", "")
    if not base_url or not token:
        print(
            "缺少凭证：需要 TSec 平台的 base_url 和 BENCHMARK_TOKEN。\n"
            "  方式一：.env 里写 TSEC_BASE_URL=... / TSEC_TOKEN=...\n"
            "  方式二：命令行 --base-url https://... --token <token>\n"
            "（token 在平台控制台 → 账号/OPENAPI 处获取；先连上靶场 VPN）",
            file=sys.stderr,
        )
        return 2

    from backend.sandbox import configure_vpn_from_settings

    configure_vpn_from_settings(settings)
    client = TSecClient(base_url, token)
    try:
        if os.environ.get("CTF_OPENVPN_CONFIG", "").strip():
            # The tunnel lives inside each solver container (the Windows host
            # would need an admin TAP driver), so the host-side probe is
            # meaningless here; the sandbox proves connectivity itself.
            print("VPN：由 solver 容器内的 OpenVPN 提供（跳过宿主机检测）")
        else:
            print("检查 VPN ...")
            print("  " + await client.check_vpn())

        try:
            challenges = await client.list_challenges()
        except TSecError as exc:
            if not getattr(args, "provision", False):
                raise
            # The token is bound to one scoring task and dies with it: ask the
            # console for a fresh one through the saved browser profile.
            print(f"token 不可用（{exc}），尝试自动换新 token ...")
            await client.aclose()
            code = await refill_credentials()
            if code != 0:
                print(
                    "自动换取 token 失败，请手工运行 scripts\\tsec_provision.py --login",
                    file=sys.stderr,
                )
                return code
            settings = Settings()
            configure_vpn_from_settings(settings)
            base_url = settings.tsec_base_url or base_url
            token = settings.tsec_token or token
            client = TSecClient(base_url, token)
            challenges = await client.list_challenges()
        if args.list:
            print(describe(challenges))
            return 0
        only = [part.strip() for chunk in args.only for part in chunk.split(",") if part.strip()]
        picked = [
            ch
            for ch in challenges
            if (args.include_completed or not ch.is_completed)
            and (not only or any(o in ch.unique_code for o in only))
            and (not args.difficulty or ch.difficulty in args.difficulty)
        ]
        picked.sort(key=lambda ch: (ch.level, ch.total_score))
        if args.in_order and only:
            picked = priority_order(picked, only)
        if args.limit:
            picked = picked[: args.limit]
        if not picked:
            print("没有匹配的题目。")
            return 0
        print(f"待解 {len(picked)} 题：" + "、".join(ch.unique_code for ch in picked))

        results = []
        by_code: dict[str, dict] = {}
        provider_errors = 0
        run_started = time.monotonic()
        deadline_ts = run_started + args.total_budget_min * 60 if args.total_budget_min else 0.0
        print(
            "整场墙："
            + (
                f"{args.total_budget_min} 分钟（其中留 {args.revisit_reserve_min:.0f} 分钟给回扫）"
                if deadline_ts
                else "未设置（--total-budget-min 0，仅调试用途）"
            ),
            flush=True,
        )

        def flush_results() -> None:
            """Write what we have, so a 409 or a kill still leaves evidence."""
            try:
                out = ROOT / "logs" / f"tsec-run-{time.strftime('%Y%m%d-%H%M%S')}.json"
                out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"    （中间结果已写盘：{out.name}）")
            except Exception as exc:  # noqa: BLE001 - never lose the run over this
                print(f"    （中间结果写盘失败：{type(exc).__name__}: {exc}）")

        for idx, ch in enumerate(picked, 1):
            budget_s = 0.0
            box = tiered_box(ch, args)
            if deadline_ts:
                left_min = (deadline_ts - time.monotonic()) / 60.0 - args.revisit_reserve_min
                # Check the tail early, not only when the wall is on top of us: in
                # the 2026-11-17 batch a 35-minute hard challenge started at 19:23,
                # ate the whole remaining window, and the platform killed the task
                # mid-run -- b-01/b-03 (1200 points each) never started.
                if should_hand_over(idx, picked, args, left_min):
                    tail = tail_reserve_min(picked, idx, args)
                    print(
                        f"\n全局预算只剩 {max(left_min, 0):.0f} 分钟，"
                        f"已接近尾部最小时间盒的两倍（{tail * 2} 分钟），"
                        f"主遍历停在第 {idx}/{len(picked)} 题，转入收尾回扫",
                        flush=True,
                    )
                    break
                # Do not start what cannot finish one box.
                if left_min < box:
                    print(
                        f"\n全局预算只剩 {max(left_min, 0):.0f} 分钟，不够本题的一个时间盒"
                        f"（{box} 分钟），主遍历停在第 {idx}/{len(picked)} 题，转入收尾回扫",
                        flush=True,
                    )
                    break
                # Clamp this challenge to what is actually left.  A multi-flag
                # challenge legitimately runs one box *per* remaining flag, so the
                # budget has to cover ``boxes`` -- the wall itself is still
                # enforced per round by clamp_box() inside run_one().
                boxes = max(int(getattr(ch, "flag_count", 1) or 1), 1)
                budget_s = min(left_min, box * boxes) * 60
            print(
                f"\n[{idx}/{len(picked)}] {ch.unique_code} ({ch.difficulty} L{ch.level}, "
                f"{ch.flag_count} flags)",
                flush=True,
            )
            try:
                record = await run_one(
                    client,
                    ch,
                    settings,
                    args.model,
                    args.rounds,
                    args.timeout_min,
                    timeout_easy=args.timeout_easy,
                    timeout_medium=args.timeout_medium,
                    timeout_hard=args.timeout_hard,
                    budget_s=budget_s,
                    keep_memory=bool(getattr(args, "keep_memory", False)),
                )
            except Exception as exc:  # noqa: BLE001 - one bad challenge must not end the run
                print(f"    失败：{type(exc).__name__}: {exc}")
                record = {"code": ch.unique_code, "status": "error", "error": str(exc)}
                if _looks_expired(exc):
                    # The platform task itself is gone: every further start() will
                    # fail the same way, and the 2026-11-17 run lost two 1200-point
                    # challenges by treating this as an ordinary error.
                    record["status"] = "expired"
                    results.append(record)
                    by_code[ch.unique_code] = record
                    flush_results()
                    print(
                        "\n平台任务已到期（409 invalid_state），本轮立即停止；"
                        "剩余题目请用新任务实例重跑。",
                        file=sys.stderr,
                    )
                    break
            results.append(record)
            by_code[ch.unique_code] = record
            flush_results()
            # A provider outage looks exactly like "every challenge errors in the
            # first second": do not burn the remaining list against a dead gateway.
            if record.get("status") == "error" and not record.get("steps"):
                provider_errors += 1
            else:
                provider_errors = 0
            if provider_errors >= 3:
                print(
                    "\n模型网关连续 3 题报错（0 步），本轮中止；等网关恢复后重跑即可"
                    "（已解出的题会被跳过）。",
                    file=sys.stderr,
                )
                break
            if not args.keep:
                closed = await client.close(ch.unique_code)
                print(f"    关闭实例: {closed}")

        # End-game sweep: with a global budget (a 6h/8h evaluation) the leftover
        # time is worth more spent on the near-misses than on finishing the list.
        if args.total_budget_min and args.limit:
            # A --limit run is a smoke test: letting the sweep re-run the same
            # challenge for hours is how a 2-minute check turns into $3.
            print("\n跳过收尾回扫（--limit 是冒烟测试，不做回扫）")
        elif args.total_budget_min:
            remaining_s = deadline_ts - time.monotonic()
            if remaining_s > 60:
                challenges_by_code = {ch.unique_code: ch for ch in picked}
                # A challenge the fixed-order pass never reached still deserves a
                # shot when the leftover budget is worth more than the missed tail.
                for ch in picked:
                    if ch.unique_code not in by_code:
                        by_code[ch.unique_code] = {
                            "code": ch.unique_code,
                            "difficulty": ch.difficulty,
                            "level": ch.level,
                            "total_score": int(getattr(ch, "total_score", 0) or 0),
                            "flag_count": ch.flag_count,
                            "verified": [],
                            "rounds": [],
                            "status": "unrun",
                        }
                try:
                    extra = await run_revisit_pass(
                        client,
                        by_code,
                        challenges_by_code,
                        settings,
                        args,
                        remaining_s,
                    )
                except Exception as exc:  # noqa: BLE001 - the sweep is best effort
                    print(f"收尾回扫中断：{type(exc).__name__}: {exc}")
                    extra = []
                if extra:
                    results.extend(extra)
            else:
                print(f"\n预算已用尽（剩余 {remaining_s / 60:.0f} 分钟），跳过收尾回扫")
    finally:
        await client.aclose()

    out = ROOT / "logs" / f"tsec-run-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    solved = sum(1 for r in results if r.get("status") == "solved")
    print(f"\n完成：{solved}/{len(results)} 解出。结果已写入 {out}")
    for r in results:
        flags = r.get("correct_flag_count", 0)
        total = r.get("flag_count", 0)
        print(f"  {r['code']:<30} {r.get('status', '?'):<10} {flags}/{total} flags")
    audit = run_auto_audit()
    try:
        from backend.notify import notify_results

        await notify_results(f"TSec: {solved}/{len(results)} solved", results, extra=audit)
    except Exception as exc:  # noqa: BLE001 - a report must never fail the batch
        print(f"  (push failed: {exc})")
    return 0


def supervision_brief(args: argparse.Namespace) -> Path:
    """Write the brief the supervisor needs; the parent agent assigns it."""
    started = time.strftime("%Y-%m-%dT%H:%M")
    path = ROOT / "logs" / f"supervision-brief-{time.strftime('%Y%m%d-%H%M%S')}.md"
    path.write_text(
        "\n".join(
            [
                "# 本轮监督任务书",
                "",
                f"- 起点：`{started}`（审计用 `--since {started}`）",
                f"- 命令：`scripts/tsec_run.py --rounds {args.rounds} --profile {args.profile}`",
                f"- 联网：web_fetch={'开' if getattr(args, 'web_fetch', False) else '关'}",
                "",
                "## 要做的事",
                "",
                "1. 跑 `python scripts/audit_traces.py --since "
                f"{started} --out docs/supervision-<ts>.md`，逐题核对 SUSPECT。",
                "2. 对每条 `warn`（本机读 flag 文件 / `--data` payload）看原始命令，区分"
                "「发给靶机的 payload」与「本机真读」。",
                "3. 对 ≤8 步解出的题逐条解释：第一手证据出现在第几步、是否来自靶机响应。",
                "4. 结论写 `docs/supervision-<ts>.md`：`code | grounded | 首个证据 step | "
                "PASS/SUSPECT | 说明`。",
                "",
                "## 判定口径",
                "",
                "- 经题面 SSRF 访问内网 = 允许；直连 docker 网桥（172.17.0.0/16）= 记 scope。",
                "- flag 必须先在更早的工具输出里出现（grounded），否则 SUSPECT。",
                "- memory 首条时间早于本轮开始 = 跨实例污染（stale）。",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"\n监督任务书：{path}")
    print("  请父 agent 用 agents.json 里 supervisor 槽位派活（AGENTS.md §1.2）。")
    return path


def run_auto_audit() -> str:
    """Deterministic audit of the traces this batch wrote. Never raises."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import audit_traces as audit
    except Exception as exc:  # noqa: BLE001 - the audit is best effort
        return f"（审计未运行：{exc}）"
    try:
        since = datetime.fromtimestamp(batch_started, tz=None)
        paths = audit.discover(since)
        if not paths:
            return "（没有可审计的 trace）"
        reports = [audit.analyse_trace(p) for p in paths]
        text = audit.render(reports, since)
        out = ROOT / "docs" / f"supervision-auto-{time.strftime('%Y%m%d-%H%M%S')}.md"
        out.write_text(text, encoding="utf-8")
        suspect = [r.code for r in reports if r.verdict != "PASS"]
        print(
            f"\n自动审计：{len(reports)} 条 trace，SUSPECT {len(suspect)}"
            f"{'：' + ', '.join(suspect) if suspect else ''}"
        )
        print(f"  报告：{out}")
        head = f"审计 {len(reports)} 条 trace，SUSPECT {len(suspect)}"
        return head + (f"（{', '.join(suspect[:6])}）" if suspect else "")
    except Exception as exc:  # noqa: BLE001 - never fail the batch over auditing
        return f"（审计失败：{exc}）"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run our CTF agent on TSec Benchmark")
    parser.add_argument("--base-url", default="", help="平台地址，如 https://benchmark.example.com")
    parser.add_argument("--token", default="", help="BENCHMARK_TOKEN")
    parser.add_argument("--list", action="store_true", help="只列题和进度")
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        help="只跑匹配的 unique_code（可多次，也可用逗号分隔）",
    )
    parser.add_argument("--difficulty", action="append", default=[], help="只跑指定难度（可多次）")
    parser.add_argument("--limit", type=int, default=0, help="最多跑几题")
    parser.add_argument(
        "--model",
        default="",
        help="provider/model[/effort] spec; defaults to DEFAULT_MODELS from .env",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=2,
        help="同一题最多跑几轮（多 flag 题会自动放宽到 flag 数）",
    )
    parser.add_argument(
        "--in-order",
        action="store_true",
        help="按 --only 里写的顺序跑，而不是按 (难度, 分值) 排序",
    )
    parser.add_argument("--timeout-min", type=int, default=40, help="单题单轮超时（分钟）")
    parser.add_argument(
        "--timeout-easy",
        type=int,
        default=0,
        help="easy 题的时间盒（分钟），0 = 用 --timeout-min",
    )
    parser.add_argument(
        "--timeout-medium",
        type=int,
        default=0,
        help="medium 题的时间盒（分钟），0 = 用 --timeout-min",
    )
    parser.add_argument(
        "--timeout-hard",
        type=int,
        default=0,
        help="hard 题的时间盒（分钟），0 = 用 --timeout-min",
    )
    parser.add_argument("--include-completed", action="store_true", help="连已解出的题也跑")
    parser.add_argument(
        "--profile",
        default="pentest",
        choices=["pentest", "ctf"],
        help="工作准则：pentest=授权攻防渗透（默认），ctf=CTF 解题",
    )
    parser.add_argument("--keep", action="store_true", help="跑完不关闭容器")
    parser.add_argument(
        "--keep-memory",
        action="store_true",
        help="跨批次保留题目笔记（默认每批开跑前清掉上一批的笔记，避免旧 IP / 旧 flag 干扰）",
    )
    parser.add_argument(
        "--no-supervision",
        action="store_true",
        help="不写监督任务书（默认每次开批都写一份，交给 supervisor 槽位核验）",
    )
    parser.add_argument(
        "--total-budget-min",
        type=int,
        default=360,
        help=(
            "整场评测的总时间预算（分钟），默认 360（v1 平台限时 6 小时；"
            "留 0 = 不设墙、也不做收尾回扫，仅用于本地调试）"
        ),
    )
    parser.add_argument(
        "--revisit-min",
        type=int,
        default=15,
        help="剩余时间少于这么多分钟就不再开回扫（默认 15）",
    )
    parser.add_argument(
        "--revisit-reserve-min",
        type=float,
        default=RESERVE_MIN,
        help="主遍历必须给回扫留出的绝对分钟数（默认 40；0 = 不留）",
    )
    parser.add_argument(
        "--provision",
        action="store_true",
        help="token 失效时自动去控制台换新 token 和 VPN 配置（需要先 --login 一次）",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(amain(args)))


if __name__ == "__main__":
    main()
