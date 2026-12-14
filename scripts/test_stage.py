"""Checks for the multi-flag stage ledger (backend/stage.py) and its two gates.

Two things must hold:
  * the parser only accepts a *different* next hop (a model that writes
    ``NEXT 10.0.0.5:80`` while owning the same box has not planned anything);
  * the solver refuses one call when the ledger is due, and the refusal never
    turns into a loop -- the next call after `update_plan` goes through.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import stage  # noqa: E402
from backend.agents.solver import TracingToolset  # noqa: E402
from backend.plan import Plan  # noqa: E402

CHECKS = 0


def check(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(label)


def test_parse() -> None:
    text = (
        "OWNED 10.0.167.240:80 后台 webshell | CRED admin:Admin@123@10.0.167.240 | "
        "REACH 172.18.0.0/16 | NEXT 172.18.0.3:3306 mysql 判据 banner"
    )
    found = stage.parse(text)
    check(found["owned"] == ["10.0.167.240:80"], "owned parsed")
    check(found["next"] == ["172.18.0.3:3306"], "next parsed")
    check(found["cred"], "cred parsed")
    check(found["reach"], "reach parsed")
    check(stage.next_hop(text) == "172.18.0.3:3306", "next_hop returns the hop")
    check(stage.ready(text), "ready when owned != next")
    check(stage.parse("")["owned"] == [], "empty text parses to nothing")
    check(stage.parse("OWNED not-a-host")["owned"] == [], "bare words are not hosts")


def test_ready_needs_a_different_hop() -> None:
    same = "OWNED 10.0.0.5:80 | NEXT 10.0.0.5:80"
    check(not stage.ready(same), "owning the next hop is not a plan")
    only_next = "NEXT 10.0.0.6:22"
    check(not stage.ready(only_next), "a next hop without a pivot is not a ledger")
    only_owned = "OWNED 10.0.0.5:80"
    check(not stage.ready(only_owned), "a pivot without a next hop is not a ledger")
    prose = "我们下一步应该打内网的那台数据库服务器"
    check(not stage.ready(prose), "prose satisfies nothing")


def test_handoff_text() -> None:
    note = stage.handoff(
        "OWNED 10.0.0.5:80 | NEXT 10.0.0.6:22",
        flags_seen=1,
        total=4,
    )
    check("10.0.0.6:22" in note, "handoff names the next hop")
    check("curl" in note, "handoff gives a concrete first action")
    empty = stage.handoff("", flags_seen=1, total=4)
    check("NEXT" in empty, "missing ledger is called out")
    check(stage.handoff("", flags_seen=4, total=4) == "", "all flags means no handoff")
    check(stage.handoff("", flags_seen=1, total=1) == "", "single flag means no handoff")


def test_plan_evidence_text() -> None:
    plan = Plan()
    plan.note_evidence("OWNED 10.0.0.5:80")
    plan.note_evidence("NEXT 10.0.0.6:22")
    joined = plan.evidence_text()
    check("OWNED 10.0.0.5:80" in joined, "evidence_text keeps the lines")
    check(stage.ready(joined), "the two lines form a ledger")

    # The 2026-11-17 traces wrote OWNED/NEXT into the hypothesis or a todo and
    # left evidence empty; that must still count as a ledger.
    loose = Plan(hypothesis="OWNED 10.0.0.5:80, NEXT 10.0.0.6:22 ssh")
    check("hypothesis counts", stage.ready(loose.ledger_text()))
    check("evidence-only stays empty", not stage.ready(loose.evidence_text()))
    todo = Plan()
    todo.set_todos("OWNED 10.0.0.5:80\nNEXT 10.0.0.6:22")
    check("todos count", stage.ready(todo.ledger_text()))


def test_solver_gate_refuses_once() -> None:
    """The ledger gate must fire exactly once, and only until a NEXT exists."""

    async def _run(plan: Plan, *, due: int) -> tuple[str, int, str]:
        calls: list[str] = []
        events: list[str] = []

        async def call(name: str, args, ctx=None, tool=None):  # noqa: ARG001
            calls.append(name)
            return "ran"

        toolset = TracingToolset(
            wrapped=None,  # type: ignore[arg-type]
            tracer=None,  # type: ignore[arg-type]
            loop_detector=None,  # type: ignore[arg-type]
            step_counter=[due - 1],
        )
        toolset.wrapped = SimpleNamespace(call_tool=call)  # type: ignore[assignment]
        toolset.tracer = SimpleNamespace(  # type: ignore[assignment]
            tool_call=lambda *a, **k: None,
            tool_result=lambda *a, **k: None,
            event=lambda name, **k: events.append(name),
        )
        toolset.loop_detector = SimpleNamespace(check=lambda *a, **k: None)  # type: ignore[assignment]
        toolset._flags_seen = 1
        toolset._ledger_due = due
        deps = SimpleNamespace(
            plan=plan,
            flag_count=4,
            message_bus=None,
            settings=SimpleNamespace(),
            connection_info="",
            sandbox=None,
        )
        first = await toolset.call_tool(
            "bash", {"command": "curl -s http://x/"}, SimpleNamespace(deps=deps), SimpleNamespace(name="bash")
        )
        second = await toolset.call_tool(
            "bash", {"command": "curl -s http://y/"}, SimpleNamespace(deps=deps), SimpleNamespace(name="bash")
        )
        return str(first), len(calls), str(second)

    unplanned = Plan(hypothesis="打入口")
    first, ran, second = asyncio.run(_run(unplanned, due=5))
    check("refusal text mentions the ledger", "台账闸门" in first)
    check("refusal did not execute", ran == 0)
    check("only one call was refused", second == "ran" and ran == 1)

    planned = Plan(hypothesis="转向内网")
    planned.note_evidence("OWNED 10.0.0.5:80")
    planned.note_evidence("NEXT 10.0.0.6:22")
    first, ran, _ = asyncio.run(_run(planned, due=5))
    check("ready ledger is not refused", first == "ran" and ran == 2)


def main() -> int:
    test_parse()
    test_ready_needs_a_different_hop()
    test_handoff_text()
    test_plan_evidence_text()
    test_solver_gate_refuses_once()
    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
