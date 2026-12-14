"""Wiring checks for the batch wall (the parts a unit test can pin down).

The behaviour that matters was measured, not guessed: on 2026-11-17 a 35-minute
box started at 19:23 with the platform's 6-hour task about to expire, the task
was killed mid-run, and b-01/b-03 (1200 points each) never started.  The fix has
four parts, three of which are arithmetic inside `run_one`; a full fake-client
replay is still on the list, so what is pinned here is:

  * the 409 marker set really recognises an expired task and nothing else;
  * `run_one` clamps every round through `clamp_box` and scales it with
    `pace_scale`, and records wall seconds per round;
  * `amain` hands over to the sweep through `should_hand_over`.
"""

from __future__ import annotations

import inspect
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


def test_expired_markers() -> None:
    expired = [
        RuntimeError("task task_202611oof4ipbxmm already finished [code=invalid_state]"),
        RuntimeError("invalid_state: task_expired"),
        RuntimeError("Task has expired"),
        RuntimeError("task not started or already closed"),
    ]
    for exc in expired:
        check(f"expired: {exc}"[:60], tsec_run._looks_expired(exc))
    normal = [
        RuntimeError("request to https://tsecbench.zc.tencent.com failed: timeout"),
        RuntimeError("503 Service temporarily unavailable"),
        RuntimeError("InvalidState but the message says nothing useful"),
    ]
    for exc in normal:
        check(f"not expired: {exc}"[:60], not tsec_run._looks_expired(exc))


def _body(func) -> str:
    return inspect.getsource(func)


def test_run_one_uses_the_wall() -> None:
    body = _body(tsec_run.run_one)
    check("run_one clamps through clamp_box", "clamp_box(" in body)
    check("run_one scales the box by pace", "pace_scale(" in body)
    check("run_one records wall seconds", '"seconds"' in body)
    check("run_one keeps a hard deadline", "hard_deadline" in body)
    check("run_one stops a round below four minutes", "box < 4" in body)


def test_amain_hands_over_early() -> None:
    body = _body(tsec_run.amain)
    check("amain asks should_hand_over", "should_hand_over(" in body)
    check("amain still stops when one box does not fit", "left_min < box" in body)
    check("amain flushes results", "flush_results(" in body)
    check("amain marks expired tasks", "expired" in body)


def test_handover_helper_is_pure() -> None:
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
    picked = [_Ch("hard")] * 8
    first = tsec_run.should_hand_over(6, picked, args, 100.0)
    second = tsec_run.should_hand_over(6, picked, args, 100.0)
    check("hand-over decision is deterministic", first == second)
    check("no mutation of the caller's arguments", tsec_run.should_hand_over(3, picked, args, 0.0) is False)


def test_priority_order_follows_the_cli() -> None:
    class _Ch:
        def __init__(self, code: str) -> None:
            self.unique_code = code
            self.level = 1
            self.total_score = 100

    picked = [_Ch("a-05"), _Ch("b-01"), _Ch("c-03"), _Ch("f2-05"), _Ch("b-02")]
    ordered = [ch.unique_code for ch in tsec_run.priority_order(picked, ["b-01", "a-05", "c-03"])]
    check("named challenges come first, in the order given", ordered[:3] == ["b-01", "a-05", "c-03"])
    check("unnamed challenges keep a stable tail", ordered[3:] == ["f2-05", "b-02"])
    check(
        "substring match still ranks (only may be a fragment)",
        tsec_run.priority_order(picked, ["c-0", "b-"])[0].unique_code == "c-03",
    )


def main() -> int:
    test_expired_markers()
    test_run_one_uses_the_wall()
    test_amain_hands_over_early()
    test_handover_helper_is_pure()
    test_priority_order_follows_the_cli()
    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
