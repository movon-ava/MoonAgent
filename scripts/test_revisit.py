"""Unit checks for the end-game revisit sweep in scripts/tsec_run.py.

The sweep decides which unsolved challenges get the leftover budget, so the
ranking has to be predictable: worth-most-per-flag first, then closest to
solved, then cheapest.  The budget helpers must never let a challenge run past
the global wall.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# Importing the runner touches argparse/env only at call time, so this is safe.
import tsec_run  # noqa: E402

CHECKS = 0


def check(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(label)


def record(
    code: str,
    *,
    status="unsolved",
    flags=0,
    total=1,
    level=1,
    score=100,
    rounds=None,
) -> dict:
    return {
        "code": code,
        "status": status,
        "correct_flag_count": flags,
        "flag_count": total,
        "level": level,
        "total_score": score,
        "rounds": [{"round": 1, "status": "timeout", "steps": 40}] if rounds is None else rounds,
    }


def test_solved_is_skipped() -> None:
    records = {"a": record("a", status="solved", flags=1)}
    check(tsec_run.revisit_candidates(records) == [], "solved challenges must not be revisited")


def test_infra_failures_are_skipped() -> None:
    records = {
        "err": record("err", rounds=[{"round": 1, "status": "error", "steps": 0}]),
        "dead": record("dead", rounds=[{"round": 1, "status": "target_down", "steps": 4}]),
    }
    check(tsec_run.revisit_candidates(records) == [], "transport/dead runs are not candidates")


def test_timeout_is_a_candidate() -> None:
    records = {"a-03": record("a-03")}
    picked = tsec_run.revisit_candidates(records)
    check([r["code"] for r in picked] == ["a-03"], "a real timeout is worth another look")


def test_unrun_challenge_is_a_candidate() -> None:
    records = {"b-02": record("b-02", status="unrun", rounds=[])}
    picked = tsec_run.revisit_candidates(records)
    check(
        [r["code"] for r in picked] == ["b-02"],
        "a challenge the pass never reached stays eligible",
    )


def test_score_per_flag_comes_first() -> None:
    records = {
        "cheap": record("cheap", flags=1, total=1, score=100),
        "big": record("big", flags=0, total=6, score=1800),
        "mid": record("mid", flags=2, total=4, score=600),
    }
    picked = [r["code"] for r in tsec_run.revisit_candidates(records)]
    # 1800/6 = 300, 600/4 = 150, 100/1 = 100
    check(picked == ["big", "mid", "cheap"], f"score per flag decides first (got {picked})")


def test_ratio_breaks_score_ties() -> None:
    records = {
        "half": record("half", flags=2, total=4, score=400),
        "quarter": record("quarter", flags=1, total=4, score=400),
    }
    picked = [r["code"] for r in tsec_run.revisit_candidates(records)]
    check(picked == ["half", "quarter"], f"same per-flag value -> closer first (got {picked})")


def test_cheaper_breaks_ties() -> None:
    records = {
        "slow": record("slow", rounds=[{"round": 1, "status": "timeout", "steps": 90}]),
        "fast": record("fast", rounds=[{"round": 1, "status": "timeout", "steps": 30}]),
    }
    picked = [r["code"] for r in tsec_run.revisit_candidates(records)]
    check(picked == ["fast", "slow"], f"same value/ratio -> cheaper first (got {picked})")


def test_rank_is_stable_for_equal_records() -> None:
    records = {"a": record("a"), "b": record("b")}
    first = [r["code"] for r in tsec_run.revisit_candidates(records)]
    second = [r["code"] for r in tsec_run.revisit_candidates(records)]
    check(first == second, "ranking must be deterministic")


def test_clamp_box() -> None:
    now = 1000.0
    # 60 minutes to the wall: a 35-minute box fits untouched.
    check(tsec_run.clamp_box(35, now + 3600, now) == 35, "box fits: unchanged")
    # 10 minutes to the wall: the box shrinks to what is left.
    check(tsec_run.clamp_box(35, now + 600, now) == 10, "wall clamps the box")
    # Past the wall nothing is left.
    check(tsec_run.clamp_box(35, now - 60, now) == 0, "past the wall -> zero")
    # No global budget (deadline 0) keeps the configured box.
    check(tsec_run.clamp_box(20, 0, now) == 20, "no deadline -> configured box")


def test_tiered_box_and_budget_flags() -> None:
    import argparse

    args = argparse.Namespace(timeout_min=40, timeout_easy=12, timeout_medium=20, timeout_hard=35)

    class Ch:
        def __init__(self, difficulty: str) -> None:
            self.difficulty = difficulty

    check(tsec_run.tiered_box(Ch("easy"), args) == 12, "easy box")
    check(tsec_run.tiered_box(Ch("hard"), args) == 35, "hard box")
    check(tsec_run.tiered_box(Ch("unknown"), args) == 40, "unknown falls back to --timeout-min")
    source = (ROOT / "scripts" / "tsec_run.py").read_text(encoding="utf-8")
    check("--total-budget-min" in source, "the runner exposes --total-budget-min")
    check("--revisit-min" in source, "the runner exposes --revisit-min")
    check("--revisit-reserve-min" in source, "the runner exposes --revisit-reserve-min")
    check("revisit_candidates(" in source, "the sweep is wired into amain")
    check("budget_s=" in source, "the per-challenge budget reaches run_one")


def test_expired_task_is_recognised() -> None:
    """A 409 from the platform means stop, not "retry the next challenge"."""
    expired = [
        "TSecError: task task_202611oof4ipbxmm already finished [code=invalid_state] [http=409]",
        "InvalidState: task is already finished",
        "TSecError: task_expired",
    ]
    ordinary = [
        "TSecError: request timed out",
        "ModelHTTPError: 503 Service temporarily unavailable",
        "TSecError: challenge not found",
    ]
    for text in expired:
        check(tsec_run._looks_expired(RuntimeError(text)), f"expired: {text[:40]}")
    for text in ordinary:
        check(not tsec_run._looks_expired(RuntimeError(text)), f"not expired: {text[:40]}")

    source = (ROOT / "scripts" / "tsec_run.py").read_text(encoding="utf-8")
    check('"expired"' in source, "the runner records status=expired")
    check("flush_results()" in source, "results are flushed as the pass goes")
    check("_looks_expired(" in source, "the runner uses the expiry check")


def main() -> int:
    test_solved_is_skipped()
    test_infra_failures_are_skipped()
    test_timeout_is_a_candidate()
    test_unrun_challenge_is_a_candidate()
    test_score_per_flag_comes_first()
    test_ratio_breaks_score_ties()
    test_cheaper_breaks_ties()
    test_rank_is_stable_for_equal_records()
    test_clamp_box()
    test_tiered_box_and_budget_flags()
    test_expired_task_is_recognised()
    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
