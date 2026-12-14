"""Rolling attachment-only training pool.

Competition batches arrive as a pile of attachment challenges. Instead of one
fixed wave, keep ``--lanes`` solvers busy: whenever a challenge finishes, take
the next unsolved attachment challenge from the queue. The lane count is
re-checked against free RAM before every refill, so a machine with spare memory
runs wider and a tight one shrinks instead of thrashing.

Every solver is started through ``backend.cli --round 1 --pick <name>`` so it
gets the normal pipeline (skills, chains, evidence gate, writeups).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
PY = ROOT / ".venv" / "Scripts" / "python.exe"


def _free_gb() -> float:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return stat.ullAvailPhys / (1024**3)
    except Exception:  # noqa: BLE001 - best effort, the guard just gets conservative
        return 2.0


def _queue(
    platform: str,
    game: str,
    directions: list[str],
    limit: int,
    container_pref: str = "misc,web,pwn",
) -> list[tuple[str, bool]]:
    import asyncio

    from backend.config import Settings
    from backend.platform import make_platform

    async def _run() -> list[tuple[str, bool]]:
        settings = Settings(_env_file=".env")
        settings.platform = platform
        if game:
            settings.ret2shell_game = game
        client = make_platform(settings)
        try:
            solved = await client.fetch_solved_names()
            rows = await client.fetch_all_challenges()
        finally:
            await client.close()
        picked: list[tuple[str, bool]] = []
        for row in rows:
            name = str(row.get("name") or "")
            if not name or name in solved:
                continue
            if directions:
                tags = str(row.get("tags") or "") + str(row.get("category") or "")
                if not any(d.lower() in tags.lower() for d in directions):
                    continue
            picked.append((name, bool(row.get("has_container")), str(row.get("category") or "").lower()))
        # Attachments first (cheap, share RAM); containers afterwards, misc before web/pwn.
        pref = [item.strip().lower() for item in container_pref.split(",") if item.strip()]

        def rank(item: tuple[str, bool, str]) -> tuple[int, int, str]:
            _, container, category = item
            try:
                cat_rank = pref.index(category)
            except ValueError:
                cat_rank = len(pref)
            return (1 if container else 0, cat_rank, item[0])

        picked.sort(key=rank)
        return [(name, container) for name, container, _ in picked[:limit]]

    return asyncio.run(_run())


def _spawn(name: str, platform: str, game: str, timeout: int, writeup: bool) -> tuple[str, subprocess.Popen[bytes], Path]:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:40]
    log = LOGS / f"batch-{safe}.log"
    argv = [
        str(PY),
        "-m",
        "backend.cli",
        "--platform",
        platform,
        "--round",
        "1",
        "--pick",
        name,
        "--challenge-timeout",
        str(timeout),
    ]
    if game:
        argv += ["--game", game]
    if writeup:
        argv += ["--writeup"]
    env = dict(os.environ)
    env.setdefault("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    env.setdefault("LLM_TRUST_ENV", "0")
    env.setdefault("CONTAINER_MEMORY_LIMIT", "512m")
    env["PYTHONIOENCODING"] = "utf-8"
    handle = log.open("wb")
    proc = subprocess.Popen(argv, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT, env=env)
    return name, proc, log


def _status(log: Path, proc: subprocess.Popen[bytes] | None) -> tuple[str, str]:
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "starting", ""
    flag = ""
    for line in text.splitlines():
        if "FLAG FOUND:" in line:
            flag = line.split("FLAG FOUND:", 1)[1].strip()
    if flag:
        return "solved", flag
    if "Traceback (most recent call last)" in text and proc is not None and proc.poll() is not None:
        return "crashed", ""
    if "No flag found" in text or "GAVE UP" in text:
        return "failed", ""
    if "timed out after" in text:
        return "timeout", ""
    if proc is not None and proc.poll() is not None:
        return "done", ""
    return "running", ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", default="ctfplus")
    parser.add_argument("--game", default="")
    parser.add_argument("--lanes", type=int, default=5)
    parser.add_argument("--slot-gb", type=float, default=0.35)
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--poll", type=float, default=60.0)
    parser.add_argument("--directions", default="", help="comma separated tag filters, empty = any")
    parser.add_argument("--limit", type=int, default=40, help="how many challenges to consider")
    parser.add_argument(
        "--container-pref",
        default="misc,web,pwn",
        help="container challenge category order after the attachment ones",
    )
    parser.add_argument(
        "--max-containers",
        type=int,
        default=2,
        help="how many container challenges may run at once (platform env limit)",
    )
    parser.add_argument("--writeup", dest="writeup", action="store_true", default=True)
    parser.add_argument("--no-writeup", dest="writeup", action="store_false")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    LOGS.mkdir(exist_ok=True)

    directions = [d.strip() for d in args.directions.split(",") if d.strip()]
    queue = _queue(args.platform, args.game, directions, args.limit, args.container_pref)
    if not queue:
        print("nothing to do: no unsolved challenge found", flush=True)
        return 0
    container_set = {n for n, c in queue if c}

    attachments = [n for n, container in queue if not container]
    containers = [n for n, container in queue if container]
    print(
        f"queue: {len(attachments)} attachment(s), {len(containers)} container(s) "
        f"(container lanes capped at {args.max_containers})",
        flush=True,
    )

    running: dict[str, tuple[subprocess.Popen[bytes], Path, float]] = {}
    results: dict[str, tuple[str, str]] = {}
    started = time.time()

    def report() -> None:
        elapsed = int(time.time() - started)
        rows = [f"{n}:{s}" for n, (s, _f) in results.items()]
        rows += [f"{n}:running" for n in running]
        print(f"[{elapsed // 60}m{elapsed % 60:02d}s] " + "  ".join(sorted(rows)), flush=True)

    while attachments or containers or running:
        free = _free_gb()
        capacity = max(1, min(args.lanes, int(free // max(0.2, args.slot_gb))))
        while len(running) < capacity:
            if attachments:
                name = attachments.pop(0)
            elif containers and sum(1 for n in running if n in container_set) < args.max_containers:
                name = containers.pop(0)
            else:
                break
            running[name] = _spawn(name, args.platform, args.game, args.timeout, args.writeup)[1:] + (time.time(),)
            print(f"start {name} ({len(running)}/{capacity} lanes, free {free:.1f} GB)", flush=True)
        time.sleep(min(args.poll, 10))
        for name in list(running):
            proc, log, _t0 = running[name]
            state, flag = _status(log, proc)
            if state != "running":
                running.pop(name)
                results[name] = (state, flag)
                print(f"finish {name}: {state}" + (f" {flag}" if flag else ""), flush=True)
        if int(time.time() - started) % 300 < args.poll:
            report()

    solved = {n: f for n, (s, f) in results.items() if s == "solved"}
    print("\nchallenge  status   flag", flush=True)
    print("-" * 60, flush=True)
    for name, (state, flag) in sorted(results.items()):
        print(f"{name:<24} {state:<9} {flag}", flush=True)
    print(f"\n{len(solved)}/{len(results)} solved in {int((time.time() - started) // 60)} min", flush=True)
    (LOGS / f"batch-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(
        json.dumps({"results": {k: {"status": v[0], "flag": v[1]} for k, v in results.items()}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
