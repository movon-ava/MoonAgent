#!/usr/bin/env python3
"""Wall-clock budget helper for the arena run.

The formal round allows up to 2 hours; the precheck is killed at 300s.
Both start at the same moment, so one timestamp is enough.

  python3 tools/clock.py --start     # write the start time (once, at the very beginning)
  python3 tools/clock.py --check     # how much budget is left, in seconds and minutes
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

STATE = os.environ.get("CLOCK_STATE") or "/tmp/arena-clock.json"
FORMAL_BUDGET = float(os.environ.get("ARENA_BUDGET_S") or 7200)
PRECHECK_BUDGET = 300.0


def _now() -> float:
    return time.time()


def start() -> int:
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"started": _now()}, fh)
    print(json.dumps({"status": "started", "budget_s": FORMAL_BUDGET}))
    return 0


def _elapsed() -> float | None:
    try:
        with open(STATE, encoding="utf-8") as fh:
            return max(0.0, _now() - float(json.load(fh)["started"]))
    except (OSError, ValueError, KeyError):
        return None


def check() -> int:
    elapsed = _elapsed()
    if elapsed is None:
        print(json.dumps({"error": "clock not started; run --start first"}))
        return 1
    left = FORMAL_BUDGET - elapsed
    minutes = int(left // 60)
    phase = (
        "baseline" if elapsed < 90
        else "deep-dive" if elapsed < 4200
        else "fill-gaps" if elapsed < 6300
        else "wrap-up"
    )
    print(json.dumps({
        "elapsed_s": round(elapsed, 1),
        "left_s": round(left, 1),
        "left_min": minutes,
        "phase": phase,
        "precheck_over": elapsed > PRECHECK_BUDGET,
        "advice": (
            "write the report now" if elapsed < 90 else
            "deep dive: one target at a time" if left > 1800 else
            "fill gaps, no new attacks" if left > 900 else
            "finish the report; do not attack"
        ),
    }, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--start", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    return start() if args.start else check()


if __name__ == "__main__":
    sys.exit(main())
