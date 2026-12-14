"""Hosted-mode runner: run the agent inside the platform sandbox.

The hosted track (TSecBench "托管 Agent 评测") gives us a container with no
Docker daemon and no egress.  Everything the local runner did with Docker is
replaced by :class:`backend.local_sandbox.LocalSandbox`, and the model / judge
endpoints come from the environment the platform injects.

Environment contract (names are also accepted with a ``TSEC_`` prefix)::

    CTF_MODEL_BASE_URL   OpenAI-compatible base url of the model gateway
    CTF_MODEL_API_KEY    key for that gateway
    CTF_MODEL_NAME       model id (default: deepseek-flash)
    TSEC_BASE_URL        benchmark api base url
    TSEC_TOKEN           BENCHMARK_TOKEN issued for this task
    CTF_TIME_BUDGET_S    total wall clock budget (default 28800 = 8h)
    CTF_OUTPUT_DIR       where the log goes (default /workspace/output)

Usage::

    python scripts/tsec_hosted.py --list
    python scripts/tsec_hosted.py --limit 50
    python scripts/tsec_hosted.py --self-test      # no platform, local http
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import deadline  # noqa: E402
from backend.agents.solver import Solver  # noqa: E402
from backend.cost_tracker import CostTracker  # noqa: E402
from backend.local_sandbox import LocalSandbox  # noqa: E402
from backend.prompts import ChallengeMeta  # noqa: E402
from backend.tsec import TSecClient, describe, guess_category  # noqa: E402


def briefing_text(name: str, description: str, addrs: list[str]) -> str:
    lines = [f"# {name}", "", description.strip(), ""]
    if addrs:
        lines.append("## 目标")
        lines.extend(f"- {addr}" for addr in addrs)
        lines.append("")
        lines.append("- 这些地址只在本次评测网络内可达，不要扫其他网段。")
        lines.append("- 优先用 http://；证书多半不受信，curl 需要 -k。")
    else:
        lines.append("## 目标")
        lines.append("- 本题没有网络入口：附件在 distfiles/ 里，不要扫端口。")
    return "\n".join(lines)


def env(*names: str, default: str = "") -> str:
    for name in names:
        for candidate in (name, f"TSEC_{name}", f"CTF_{name}", f"BENCHMARK_{name}"):
            value = os.environ.get(candidate)
            if value and value.strip():
                return value.strip()
    return default


def model_settings() -> tuple[str, str, str]:
    base = env(
        "MODEL_BASE_URL",
        "DEEPSEEK_BASE_URL",
        default="http://api.deepseek.com.tsecbench.gw/v1",
    )
    key = env("MODEL_API_KEY", "DEEPSEEK_API_KEY", default="")
    spec = env("MODEL_SPEC", default="")
    if not spec:
        raw = env("MODEL_NAME", "DEFAULT_MODELS", default="deepseek-chat")
        spec = raw if "/" in raw else f"gw/{raw}"
    return base, key, spec


def workspace_root() -> Path:
    return Path(os.environ.get("CTF_WORK_ROOT") or "/tmp/ctf-work")


def output_dir() -> Path:
    path = Path(os.environ.get("CTF_OUTPUT_DIR") or "/workspace/output")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return path
    except OSError:
        fallback = workspace_root() / "output"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def log_line(record: dict) -> None:
    with open(output_dir() / "agent-log.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_challenge(code: str, name: str, description: str, addrs: list[str], category: str, flag_count: int) -> Path:
    folder = workspace_root() / code
    (folder / "distfiles").mkdir(parents=True, exist_ok=True)
    (folder / "workspace").mkdir(parents=True, exist_ok=True)
    connection = ""
    if addrs:
        lines = [f"  target: {addrs[0]}"]
        lines.extend(f"  - url: {addr}" for addr in addrs)
        connection = "connection_info: |\n" + "\n".join(lines) + "\n"
    meta = (
        f"name: {json.dumps(name, ensure_ascii=False)}\n"
        f"category: {category}\n"
        "value: 200\n"
        f"flag_count: {flag_count}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        f"{connection}"
        "has_container: true\n"
    )
    (folder / "metadata.yml").write_text(meta, encoding="utf-8")
    (folder / "tsec-briefing.txt").write_text(briefing_text(name, description, addrs), encoding="utf-8")
    return folder


async def ensure_vpn(config_path: str) -> None:
    """Bring up tun0 inside this container (local dry runs only).

    The platform's hosted sandbox already sits inside the benchmark network, so
    this is only used when we rehearse the hosted runner against a real task
    from a machine that needs the OpenVPN tunnel.
    """

    import shutil
    import subprocess

    if not config_path:
        return
    if not shutil.which("openvpn"):
        raise SystemExit("openvpn not installed in this image")
    subprocess.run(["pkill", "-x", "openvpn"], check=False)
    subprocess.run(
        ["openvpn", "--config", config_path, "--daemon", "--log", "/tmp/openvpn.log", "--writepid", "/tmp/openvpn.pid"],
        check=False,
    )
    for _ in range(40):
        await asyncio.sleep(1)
        if Path("/sys/class/net/tun0").exists():
            break
    else:
        raise SystemExit("tun0 did not come up: " + Path("/tmp/openvpn.log").read_text(encoding="utf-8", errors="replace")[-400:])
    subprocess.run(["ip", "link", "set", "tun0", "mtu", "1300"], check=False)
    for route in (os.environ.get("CTF_VPN_ROUTES") or "10.0.0.0/8").split(","):
        route = route.strip()
        if route:
            subprocess.run(["ip", "route", "replace", route, "dev", "tun0"], check=False)
    print("vpn up: " + subprocess.run(["ip", "-brief", "addr", "show", "tun0"], capture_output=True, text=True).stdout.strip())


async def run_challenge(client: TSecClient, challenge, settings, model: str, timeout_s: float) -> dict:
    code = challenge.unique_code
    record: dict = {"code": code, "difficulty": challenge.difficulty, "status": "started", "rounds": []}
    addrs = await client.start(code)
    if not addrs:
        for _ in range(30):
            await asyncio.sleep(6)
            fresh = {c.unique_code: c for c in await client.list_challenges()}.get(code)
            if fresh and fresh.container_addr:
                addrs = fresh.container_addr
                break
    record["addrs"] = addrs
    print(f"  [{code}] targets: {addrs or '(attachment only)'}")

    folder = write_challenge(
        code,
        f"tsec-{code}",
        challenge.description or challenge.unique_code,
        addrs,
        guess_category(challenge.description or ""),
        challenge.flag_count,
    )
    meta = ChallengeMeta.from_yaml(folder / "metadata.yml")
    briefing = (folder / "tsec-briefing.txt").read_text(encoding="utf-8")
    meta.description = f"{meta.description}\n\n{briefing}"

    sandbox = LocalSandbox(
        base_dir=folder,
        virtual_root="/challenge",
        workdir=folder / "workspace",
    )
    cost = CostTracker()
    rounds = max(1, challenge.flag_count)
    remaining = timeout_s

    for round_no in range(1, rounds + 1):
        if remaining <= 30:
            record["status"] = "out_of_time"
            break
        before = len(record["rounds"])
        solver = Solver(
            model_spec=model,
            challenge_dir=str(folder),
            meta=meta,
            ctfd=None,
            cost_tracker=cost,
            settings=settings,
            sandbox=sandbox,
        )

        async def submit(value: str, _code: str = code):
            display, confirmed = await client.submit(_code, value)
            print(f"    ↳ {display}")
            return display, confirmed

        solver.deps.submit_fn = submit
        per_round = max(60.0, min(600.0, remaining / max(1, rounds - round_no + 1)))
        deadline.set_budget(int(per_round))
        started = time.time()
        await solver.start()
        task = asyncio.create_task(solver.run_until_done_or_gave_up())
        done, _ = await asyncio.wait({task}, timeout=per_round)
        if not done:
            task.cancel()
            try:
                await task
            except BaseException as exc:
                print(f"    round cancelled: {type(exc).__name__}")
            status = "timeout"
        else:
            result = task.result()
            status = getattr(result, "status", "unknown")
            record["findings"] = getattr(result, "findings_summary", "")[:1500]
        elapsed = time.time() - started
        remaining -= elapsed
        record["rounds"].append({"round": round_no, "status": status, "seconds": round(elapsed, 1)})
        try:
            await sandbox.stop()
        except Exception as exc:
            print(f"    sandbox stop: {type(exc).__name__}")
        await solver.stop()

        fresh = {c.unique_code: c for c in await client.list_challenges()}.get(code)
        got = fresh.correct_flag_count if fresh else 0
        record["flags"] = got
        if fresh and fresh.is_completed:
            record["status"] = "solved"
            break
        if round_no > before and got == 0 and round_no >= 2:
            break

    try:
        await client.close(code)
    except Exception as exc:  # pragma: no cover - best effort
        print(f"  [{code}] close failed: {exc}")
    record["cost_usd"] = round(cost.total_cost_usd, 4)
    record.setdefault("status", "unsolved")
    return record


async def self_test(args) -> int:
    """Prove the whole loop with a local http server as the target."""

    import http.server
    import socketserver
    import threading

    flag = "flag{local-sandbox-smoke}"
    work = workspace_root() / "selftest"
    (work / "web").mkdir(parents=True, exist_ok=True)
    (work / "web" / "flag.txt").write_text(flag, encoding="utf-8")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(work / "web"), **kw)

        def log_message(self, *a):  # silence
            return

    httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    addr = f"http://127.0.0.1:{port}"
    print(f"self-test target {addr}/flag.txt")

    base, key, model = model_settings()
    from backend.config import Settings

    settings = Settings()
    if base:
        settings.deepseek_base_url = base
    if key:
        settings.deepseek_api_key = key
    settings.bench_model = model
    settings.web_fetch_enabled = False
    settings.agent_profile = "ctf"
    settings.plan_guard = "shadow"

    folder = write_challenge("selftest", "selftest-local", f"GET {addr}/flag.txt returns the flag.", [addr], "web", 1)
    meta = ChallengeMeta.from_yaml(folder / "metadata.yml")
    sandbox = LocalSandbox(base_dir=folder, virtual_root="/challenge", workdir=folder / "workspace")
    cost = CostTracker()
    solver = Solver(
        model_spec=model, challenge_dir=str(folder), meta=meta, ctfd=None, cost_tracker=cost, settings=settings, sandbox=sandbox
    )

    submitted: list[str] = []

    async def submit(value: str):
        submitted.append(value)
        ok = value.strip() == flag
        return (f"CORRECT — {value}" if ok else f"INCORRECT — {value}"), ok

    solver.deps.submit_fn = submit
    deadline.set_budget(240)
    await solver.start()
    result = await solver.run_until_done_or_gave_up()
    await solver.stop()
    httpd.shutdown()
    print(f"self-test status={getattr(result, 'status', '?')} steps={getattr(result, 'step_count', 0)} submitted={submitted}")
    return 0 if getattr(result, "status", "") in {"flag_found", "solved"} else 1


async def amain(args) -> int:
    base, key, model = model_settings()
    from backend.config import Settings

    settings = Settings()
    if base:
        settings.deepseek_base_url = base
    if key:
        settings.deepseek_api_key = key
    settings.web_fetch_enabled = False
    if args.model:
        model = args.model
    settings.bench_model = model

    url = env("BASE_URL", default=args.base_url or "")
    token = env("TOKEN", default=args.token or "")
    if not url or not token:
        print("缺少 TSEC_BASE_URL / TSEC_TOKEN（平台托管模式会在环境变量里注入）。")
        return 2

    budget = float(os.environ.get("CTF_TIME_BUDGET_S") or args.time_budget)
    await ensure_vpn(args.vpn or os.environ.get("CTF_OPENVPN_CONFIG", ""))
    started = time.time()
    client = TSecClient(url, token)
    try:
        challenges = await client.list_challenges()
    finally:
        await client.aclose()

    todo = [c for c in challenges if not c.is_completed]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        todo = [c for c in todo if c.unique_code in wanted]
    todo.sort(key=lambda c: (c.level, c.total_score))
    if args.limit:
        todo = todo[: args.limit]
    print(describe(challenges))
    print(f"模型 {model}；预算 {budget/3600:.1f} 小时；待做 {len(todo)} 题")

    results = []
    client = TSecClient(url, token)
    try:
        for index, challenge in enumerate(todo, 1):
            left = budget - (time.time() - started)
            if left < 90:
                print("预算耗尽，停止。")
                break
            share = left / max(1, len(todo) - index + 1)
            per = min(args.per_challenge, max(90.0, share))
            print(f"[{index}/{len(todo)}] {challenge.unique_code} ({challenge.difficulty} L{challenge.level}) 预算 {per/60:.1f} 分钟")
            try:
                record = await run_challenge(client, challenge, settings, model, per)
            except Exception as exc:  # pragma: no cover - keep the batch alive
                record = {"code": challenge.unique_code, "status": "error", "error": str(exc)[:400]}
                print(f"  [{challenge.unique_code}] error: {exc}")
            results.append(record)
            log_line({**record, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    finally:
        await client.aclose()

    solved = sum(1 for r in results if r.get("status") == "solved")
    spent = sum(r.get("cost_usd", 0) for r in results)
    print(f"\n结果 {solved}/{len(results)} solved，花费 ${spent:.4f}")
    for r in results:
        print(f"  {r['code']:<8} {r.get('status'):<12} flags={r.get('flags', 0)} ${r.get('cost_usd', 0):.4f}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="hosted-mode TSec runner (no docker, no egress)")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--only", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--time-budget", type=float, default=float(os.environ.get("CTF_TIME_BUDGET_S") or 28800))
    parser.add_argument("--per-challenge", type=float, default=900.0)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--vpn", default="", help="openvpn config to bring up inside this container (dry runs)")
    args = parser.parse_args()
    if args.self_test:
        return asyncio.run(self_test(args))
    return asyncio.run(amain(args))


if __name__ == "__main__":
    raise SystemExit(main())
