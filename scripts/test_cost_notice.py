"""Checks for the cost-aware notice (a solved-but-expensive task looks doomed)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.agents.solver import TracingToolset  # noqa: E402

passed = 0
failed: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed
    if condition:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed.append(name)
        print(f"  FAIL {name} {detail}")


class _Tracker:
    def __init__(self, cost: float) -> None:
        self.total_cost_usd = cost


def _toolset(**kwargs) -> TracingToolset:
    return TracingToolset(
        wrapped=None,
        tracer=None,
        loop_detector=None,
        step_counter=[0],
        **kwargs,
    )


def test_bands() -> None:
    print("cost bands fire once each")
    tracker = _Tracker(0.0)
    ts = _toolset(cost_tracker=tracker)
    check("free run says nothing", ts.cost_notice(10) == "")
    tracker.total_cost_usd = 0.06
    first = ts.cost_notice(10)
    check("first band speaks", "成本观测" in first and "$0.06" in first, first)
    check("same band stays quiet", ts.cost_notice(20) == "")
    tracker.total_cost_usd = 0.13
    second = ts.cost_notice(20)
    check("second band speaks", "成本观测" in second and "$0.13" in second, second)
    tracker.total_cost_usd = 0.30
    third = ts.cost_notice(30)
    check("third band speaks", "成本观测" in third, third)
    check("nothing left to say", ts.cost_notice(40) == "")


def test_message_shape() -> None:
    print("the notice tells the model what to do")
    ts = _toolset(cost_tracker=_Tracker(0.2))
    text = ts.cost_notice(31)
    check("mentions narrowing scope", "缩小验证范围" in text, text)
    check("mentions rule_out", "rule_out" in text, text)
    check("no tracker means silence", _toolset().cost_notice(10) == "")


def test_explicit_cost() -> None:
    print("explicit cost wins over the tracker")
    ts = _toolset(cost_tracker=_Tracker(0.0))
    check("explicit value used", "成本观测" in ts.cost_notice(10, cost_usd=0.11))


def main() -> int:
    test_bands()
    test_message_shape()
    test_explicit_cost()
    print()
    if failed:
        print(f"{len(failed)} FAILED: {failed}")
        return 1
    print(f"ALL {passed} COST NOTICE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
