"""Checks for the pace-scaled time box (scripts/tsec_run.py: pace_scale).

The evidence behind it, from one batch on the same platform and model:

    a-03  47 steps / 20.2 min = 25.8 s/step -> killed by the box, work left
    c-01 123 steps / 19.0 min =  9.3 s/step -> solved inside the same box

so the box has to follow observed pace instead of the difficulty label alone.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import tsec_run  # noqa: E402

CHECKS = 0


def check(name: str, condition: bool) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(name)


def test_no_history() -> None:
    check("empty rounds -> 1.0", tsec_run.pace_scale([]) == 1.0)
    broke = [{"steps": 0, "seconds": 0}, {"steps": 3, "seconds": 90}]
    check("few steps are ignored", tsec_run.pace_scale(broke) == 1.0)
    bad = [{"steps": "x", "seconds": "y"}]
    check("junk entries are ignored", tsec_run.pace_scale(bad) == 1.0)


def test_bands() -> None:
    fast = [{"steps": 100, "seconds": 100 * 5.0}]
    check("5 s/step shrinks", tsec_run.pace_scale(fast) == tsec_run.SCALE_FAST)
    normal = [{"steps": 50, "seconds": 50 * 10.0}]
    check("10 s/step neutral", tsec_run.pace_scale(normal) == 1.0)
    slow = [{"steps": 20, "seconds": 20 * 16.0}]
    check("16 s/step grows", tsec_run.pace_scale(slow) == tsec_run.SCALE_SLOW)
    slower = [{"steps": 47, "seconds": 47 * 25.8}]
    check("25.8 s/step (a-03) grows most", tsec_run.pace_scale(slower) == tsec_run.SCALE_VERY_SLOW)


def test_multi_round_weighting() -> None:
    rounds = [
        {"steps": 10, "seconds": 300},  # 30 s/step
        {"steps": 90, "seconds": 900},  # 10 s/step
    ]
    pooled = (300 + 900) / 100
    check("rounds are pooled by step count", pooled == 12.0)
    check("12 s/step is still neutral", tsec_run.pace_scale(rounds) == 1.0)
    slower = [
        {"steps": 10, "seconds": 250},  # 25 s/step
        {"steps": 90, "seconds": 1350},  # 15 s/step
    ]
    check("pooled 16 s/step lands in the slow band", tsec_run.pace_scale(slower) == tsec_run.SCALE_SLOW)
    check("scale stays bounded", 0.5 < tsec_run.pace_scale(slower) <= 2.0)


def test_box_scaling_composition() -> None:
    class _Challenge:
        difficulty = "medium"

    class _Args:
        timeout_easy = 12
        timeout_medium = 20
        timeout_hard = 35
        timeout_min = 20

    args = _Args()
    challenge = _Challenge()
    base = tsec_run.tiered_box(challenge, args)
    check("base box is the medium band", base == 20)
    scaled = int(base * tsec_run.pace_scale([{"steps": 47, "seconds": 47 * 26.0}]))
    check("slow challenge gets 30 minutes", scaled == 30)
    fast = int(base * tsec_run.pace_scale([{"steps": 120, "seconds": 120 * 4.0}]))
    check("fast challenge is trimmed", fast == 17)
    walled = tsec_run.clamp_box(30, deadline_ts=0)
    check("no wall means no clamp", walled == 30)


def test_hand_over() -> None:
    class _Ch:
        def __init__(self, difficulty: str) -> None:
            self.difficulty = difficulty
            self.flag_count = 1

    class _Args:
        timeout_easy = 12
        timeout_medium = 20
        timeout_hard = 35
        timeout_min = 20

    args = _Args()
    picked = [_Ch("easy")] * 4 + [_Ch("hard")] * 2 + [_Ch("easy")] * 3
    check("first challenge never hands over", not tsec_run.should_hand_over(1, picked, args, 0.0))
    check("only every fifth", not tsec_run.should_hand_over(4, picked, args, 0.0))
    # idx 6 = fifth challenge after the first -> check fires; tail here is hard/hard/easy
    check("tail reserve is the smallest upcoming box", tsec_run.tail_reserve_min(picked, 6, args) == 12)
    check("plenty of time keeps going", not tsec_run.should_hand_over(6, picked, args, 60.0))
    check("reserve at risk hands over", tsec_run.should_hand_over(6, picked, args, 23.0))
    check("boundary is inclusive", tsec_run.should_hand_over(6, picked, args, 24.0))


def main() -> int:
    test_no_history()
    test_bands()
    test_multi_round_weighting()
    test_box_scaling_composition()
    test_hand_over()
    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
