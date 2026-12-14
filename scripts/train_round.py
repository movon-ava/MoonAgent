"""Run one challenge per direction, all at the same time.

Example::

    uv run python scripts/train_round.py --platform ret2shell --timeout 30

It starts one ``backend.cli`` process per direction (web/misc/pwn/re/crypto),
each asking the platform for a single unsolved challenge (``--round 1``), then
waits for every process and prints a compact summary.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"

DIRECTIONS = ("web", "misc", "pwn", "re", "crypto")
# Ret2Shell gives every player ONE live instance at a time (game env_limit=1),
# so container challenges must run one after another while attachment
# challenges (misc/crypto/re) can still run in parallel.
CONTAINER_DIRECTIONS = ("web", "pwn")


def _spawn(direction: str, args: argparse.Namespace, challenge: str = "") -> tuple[str, subprocess.Popen[bytes], Path]:
    label = challenge or direction
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in label)
    log = LOGS / f"train-{safe}.log"
    cmd = [
        sys.executable,
        "-m",
        "backend.cli",
        "--platform",
        args.platform,
        "--models",
        args.models,
        "--categories",
        # An explicit challenge name is already the filter; passing a direction
        # here would drop challenges whose real category differs from the slot
        # the caller put them in (e.g. a pwn challenge listed under web).
        "all" if challenge else direction,
        "--order",
        "easy",
        "--round",
        "1",
        "--challenge-timeout",
        str(args.timeout),
        "--no-writeup",
    ]
    if challenge:
        cmd.extend(["--pick", challenge])
    if args.no_submit:
        cmd.append("--no-submit")
    if args.fresh:
        cmd.append("--fresh")
    handle = log.open("wb")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=handle, stderr=subprocess.STDOUT)
    # keep the handle alive with the process object
    proc._log_handle = handle
    return label, proc, log


_FLAG_RE = re.compile(r"(?:FLAG FOUND:|: solved )\s*(\S*\{[^}]*\})")
_CLI_CRASH_RE = re.compile(r"(Traceback \(most recent call last\)|Error: Invalid value for|usage: ctf-solve)")


def _status(log: Path, exited: bool = False) -> tuple[str, str]:
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    flag = ""
    for match in _FLAG_RE.finditer(text):
        flag = match.group(1).strip()
    if flag:
        return "solved", flag
    if "timed out after" in text.lower():
        return "timeout", ""
    if "No flag found" in text or "GAVE UP" in text:
        return "gave-up", ""
    tail = "\n".join(text.splitlines()[-6:])
    if exited and _CLI_CRASH_RE.search(tail):
        return "error", ""
    return "running", ""


def _wait(procs: list[tuple[str, subprocess.Popen[bytes], Path]], poll: float, started: float) -> None:
    pending = {label: proc for label, proc, _ in procs}
    while pending:
        time.sleep(poll)
        for label in list(pending):
            proc = pending[label]
            if proc.poll() is None:
                continue
            handle = getattr(proc, "_log_handle", None)
            if handle is not None:
                handle.close()
            pending.pop(label)
        elapsed = int(time.time() - started)
        rows = []
        for label, proc, log in procs:
            state, flag = _status(log, proc.poll() is not None)
            rows.append(f"{label}:{state}" + (f" ({flag})" if flag else ""))
        print(f"[{elapsed // 60}m{elapsed % 60:02d}s] " + "  ".join(rows), flush=True)


def _attachment_picks(platform: str, limit: int) -> list[str]:
    """Unsolved challenges that ship files and need no container.

    The 20:00 batch is attachment-only, and CTF+ exposes ``has_container`` in its
    list response, so one call is enough to pick the lanes.
    """
    try:
        import asyncio

        from backend.config import Settings
        from backend.platform import make_platform

        async def _pick() -> list[str]:
            settings = Settings(_env_file=".env")
            settings.platform = platform
            client = make_platform(settings)
            try:
                solved = await client.fetch_solved_names()
                rows = await client.fetch_all_challenges()
            finally:
                await client.close()
            names = [
                str(r.get("name") or "")
                for r in rows
                if r.get("name")
                and not r.get("has_container")
                and str(r.get("name")) not in solved
            ]
            return names[:limit]

        return asyncio.run(_pick())
    except Exception as exc:  # noqa: BLE001 - never block training on a probe
        print(f"(could not list attachment challenges: {exc})", flush=True)
        return []


def _open_picks(picks: list[str], platform: str) -> list[str]:
    """Drop challenges the platform already credits to us.

    Picking a solved one costs a 12-minute slot and produces nothing, which is
    how a "6 in parallel" wave silently turned into 1 real solve.
    """
    if not picks:
        return picks
    try:
        import asyncio

        from backend.config import Settings
        from backend.platform import make_platform

        async def _names() -> set[str]:
            settings = Settings(_env_file=".env")
            settings.platform = platform
            client = make_platform(settings)
            try:
                return await client.fetch_solved_names()
            finally:
                await client.close()

        solved = asyncio.run(_names())
    except Exception as exc:  # noqa: BLE001 - never block training on a probe
        print(f"(could not check solved state: {exc})", flush=True)
        return picks
    open_picks = [p for p in picks if p not in solved]
    skipped = [p for p in picks if p in solved]
    if skipped:
        print(f"skipping already-solved: {', '.join(skipped)}", flush=True)
    return open_picks


def _free_gb() -> float:
    """Physical memory the OS says is free, in GB (Windows: Win32_OperatingSystem)."""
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
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return 99.0
        return stat.ullAvailPhys / 1024**3
    except Exception:  # noqa: BLE001 - non-Windows or blocked
        return 99.0


def _active_waves() -> int:
    """How many backend.cli solvers are already running (any wave, any shell)."""
    try:
        import subprocess

        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
             "Where-Object { $_.CommandLine -like '*backend.cli*' }).Count"],
            capture_output=True, text=True, timeout=25,
        )
        return int((out.stdout or "0").strip() or 0)
    except Exception:  # noqa: BLE001 - best effort
        return 0


def _cleanup_containers() -> None:
    """Remove sandbox containers nobody is using (killed solvers leave them)."""
    try:
        import asyncio

        from backend.sandbox import cleanup_orphan_containers

        removed = asyncio.run(cleanup_orphan_containers(0, force=False))
        if removed:
            print(f"cleaned up {removed} leftover container(s)", flush=True)
    except Exception as exc:  # noqa: BLE001 - never block training
        print(f"(container cleanup skipped: {exc})", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="One challenge per direction, in parallel")
    parser.add_argument("--platform", default="ret2shell")
    parser.add_argument("--models", default="deepseek/deepseek-flash")
    parser.add_argument("--timeout", type=float, default=30.0, help="minutes per challenge")
    parser.add_argument("--directions", default=",".join(DIRECTIONS))
    parser.add_argument("--fresh", action="store_true", help="ignore cross-round memory")
    parser.add_argument("--no-submit", action="store_true")
    parser.add_argument("--poll", type=float, default=60.0, help="seconds between status prints")
    parser.add_argument("--challenges", default="", help="comma separated names; one process per name")
    parser.add_argument(
        "--attachments-only",
        action="store_true",
        help="pick unsolved challenges that need no container (competition batches)",
    )
    parser.add_argument(
        "--slot-gb",
        type=float,
        default=1.0,
        help="RAM budget per parallel solver (attachment challenges fit in ~1 GB)",
    )
    parser.add_argument(
        "--max-parallel",
        type=int,
        default=4,
        help="hard cap on simultaneous solvers (each one runs a 2g sandbox container)",
    )
    parser.add_argument(
        "--parallel-containers",
        dest="serial_containers",
        action="store_false",
        help="run web/pwn at the same time (only when the platform allows several live instances)",
    )
    args = parser.parse_args()

    # Chinese challenge names must survive the console codepage.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    LOGS.mkdir(exist_ok=True)
    directions = [d.strip() for d in args.directions.split(",") if d.strip()]
    picks = [c.strip() for c in args.challenges.split(",") if c.strip()] if args.challenges else []

    # Guard rails: a second wave on top of the first one exhausts the Docker VM
    # (and the Windows host) and freezes everything, including the dashboard.
    active = _active_waves()
    if active:
        print(
            f"refusing to start: {active} solver(s) from another wave are still running. "
            "Wait for them (or stop them) before starting a new wave.",
            flush=True,
        )
        return 2
    _cleanup_containers()
    free_gb = _free_gb()
    if free_gb < 1.0:
        print(
            f"refusing to start: only {free_gb:.1f} GB of RAM is free - close something "
            "heavy (browser, ToDesk, another VM) and retry.",
            flush=True,
        )
        return 2
    # Each solver runs a 2g container plus a ~200 MB Python process, and the
    # Docker VM already holds a few hundred MB of its own. Two GB per slot is
    # the safe budget; the hard cap from --max-parallel still applies.
    slots_by_ram = max(1, int(free_gb // max(0.5, args.slot_gb)))
    args.max_parallel = max(1, min(args.max_parallel, slots_by_ram))
    print(
        f"preflight: {free_gb:.1f} GB free -> {args.max_parallel} parallel solver(s) "
        f"(cap {slots_by_ram} by RAM)",
        flush=True,
    )
    started = time.time()
    if args.attachments_only and not picks:
        picks = _attachment_picks(args.platform, max(1, args.max_parallel))
        if not picks:
            print("nothing to do: no unsolved attachment challenge found", flush=True)
            return 0
        print(f"attachments only: {', '.join(picks)}", flush=True)
    if picks:
        picks = _open_picks(picks, args.platform)
        if not picks:
            print("nothing to do: every named challenge is already solved", flush=True)
            return 0
        picks = picks[: max(1, args.max_parallel)]
        procs = [_spawn(directions[0] if directions else "re", args, c) for c in picks]
        print(f"started {len(procs)} solver(s): {', '.join(d for d, _, _ in procs)}", flush=True)
        _wait(procs, args.poll, started)
    else:
        parallel = [d for d in directions if not args.serial_containers or d not in CONTAINER_DIRECTIONS]
        serial = [d for d in directions if args.serial_containers and d in CONTAINER_DIRECTIONS]
        procs = []
        if parallel:
            wave = [_spawn(d, args) for d in parallel[: max(1, args.max_parallel)]]
            procs.extend(wave)
            print(f"wave 1 (parallel): {', '.join(d for d, _, _ in wave)}", flush=True)
            _wait(wave, args.poll, started)
        for direction in serial:
            wave = [_spawn(direction, args)]
            procs.extend(wave)
            print(f"wave 2 (one at a time, env_limit=1): {direction}", flush=True)
            _wait(wave, args.poll, started)

    _cleanup_containers()
    print("\nchallenge  status   flag")
    print("-" * 60)
    solved = 0
    for direction, _, log in procs:
        state, flag = _status(log, True)
        if state == "solved":
            solved += 1
        print(f"{direction:<10} {state:<8} {flag}")
    print(f"\n{solved}/{len(procs)} solved in {int((time.time() - started) // 60)} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
