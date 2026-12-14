"""Summarise a parallel test batch: one row per ``logs/<prefix>-<challenge>.log``.

A solver keeps writing ``logs/trace-<CHALLENGE>-<model>-<stamp>.jsonl`` while it
works but only flushes the console log on exit (stdout is block-buffered when it
is redirected to a file), so liveness and cost come from the trace, not the log.

Columns: status, cost (log total, else the trace's ``usage`` events), wall-clock
minutes, tool calls, and the flag when there is one.

Usage::

    python scripts/batch_report.py --prefix r4
    python scripts/batch_report.py --prefix r4 --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"

_FLAG_RE = re.compile(r"FLAG FOUND:\s*(?P<flag>[^\n]+?)\s*$", re.M)
_TIMEOUT_RE = re.compile(r"timed out after (?P<minutes>[0-9.]+) min", re.I)
_TOTAL_RE = re.compile(r"Total:\s*\$?(?P<cost>[0-9.]+)")
_GIVE_UP_RE = re.compile(r"No flag found|GAVE UP|gave up", re.I)
_CRASH_RE = re.compile(r"Traceback \(most recent call last\)|^\w*Error: ", re.M)
_STALE_S = 180
_STAMP_RE = re.compile(r"(\d{8})-(\d{6})")


@dataclass
class Row:
    challenge: str
    status: str
    flag: str
    cost: float
    minutes: float
    steps: int


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _trace_start(path: Path) -> float:
    """Epoch seconds parsed from ``trace-CH-model-YYYYMMDD-HHMMSS.jsonl``."""
    match = _STAMP_RE.search(path.stem)
    if not match:
        return 0.0
    try:
        return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S").timestamp()
    except ValueError:
        return 0.0


def _traces(challenge: str) -> list[Path]:
    wanted = challenge.upper()
    out: list[Path] = []
    for path in LOG_DIR.glob("trace-*.jsonl"):
        parts = path.stem.split("-", 2)  # trace-<CH>-<rest>
        if len(parts) >= 2 and parts[1].upper() == wanted:
            out.append(path)
    return out


def _trace_stats(paths: list[Path]) -> tuple[float, int, float]:
    """Return (cost_usd, tool_calls, newest_mtime) over the given traces."""
    cost = 0.0
    steps = 0
    newest = 0.0
    for path in paths:
        newest = max(newest, path.stat().st_mtime)
        for line in _read(path).splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "tool_call":
                steps += 1
            elif event.get("type") == "usage":
                try:
                    cost += float(event.get("cost_usd") or 0.0)
                except (TypeError, ValueError):
                    pass
    return round(cost, 4), steps, newest


def _minutes(start: float, end: float) -> float:
    if not start or not end or end <= start:
        return 0.0
    return round((end - start) / 60.0, 1)


def summarise(path: Path) -> Row:
    text = _read(path)
    name = path.stem.split("-", 1)[1] if "-" in path.stem else path.stem
    # Only traces that belong to this batch: the same challenge has traces from
    # earlier runs, and mixing them in inflates both cost and minutes. The trace
    # file name carries its own start timestamp, so compare those directly.
    started = path.stat().st_ctime
    traces = [
        t for t in _traces(name)
        if _trace_start(t) and abs(_trace_start(t) - started) <= 600
    ]
    trace_cost, steps, newest_trace = _trace_stats(traces)
    newest = max(newest_trace, path.stat().st_mtime)
    first = min([t.stat().st_ctime for t in traces] + [path.stat().st_ctime])
    stale = (datetime.now().timestamp() - newest) > _STALE_S

    flag = _FLAG_RE.search(text)
    if flag:
        status = "solved"
    elif _TIMEOUT_RE.search(text):
        status = "timeout"
    elif _GIVE_UP_RE.search(text):
        status = "gave up"
    elif not stale:
        status = "running"
    else:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        status = "crashed" if lines and _CRASH_RE.search(lines[-1]) else "stopped"

    total = _TOTAL_RE.search(text)
    return Row(
        challenge=name,
        status=status,
        flag=(flag.group("flag").strip() if flag else ""),
        cost=float(total.group("cost")) if total else trace_cost,
        minutes=_minutes(first, newest),
        steps=steps,
    )


def _table(rows: list[Row]) -> str:
    head = f"{'challenge':<10} {'status':<9} {'cost':>7} {'min':>5} {'steps':>5}  flag"
    lines = [head, "-" * len(head)]
    for row in rows:
        lines.append(
            f"{row.challenge:<10} {row.status:<9} {row.cost:>7.2f} {row.minutes:>5.1f} "
            f"{row.steps:>5}  {row.flag}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="r4", help="log prefix, e.g. r4 for logs/r4-*.log")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)

    paths = sorted(LOG_DIR.glob(f"{args.prefix}-*.log"))
    if not paths:
        print(f"no logs matched {args.prefix}-*.log in {LOG_DIR}", file=sys.stderr)
        return 1

    rows = [summarise(path) for path in paths]
    rows.sort(key=lambda r: (r.status != "solved", r.status, r.challenge))

    if args.json:
        print(json.dumps([asdict(r) for r in rows], ensure_ascii=False, indent=2))
        return 0

    print(_table(rows))
    solved = [r for r in rows if r.status == "solved"]
    cost = sum(r.cost for r in rows)
    print()
    print(
        f"{len(solved)}/{len(rows)} solved, total ${cost:.2f}, "
        f"at {datetime.now().strftime('%H:%M:%S')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


