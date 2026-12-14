"""Checks for the multi-flag stage ledger (b-01/b-02/b-03 failure mode)."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.agents.solver import TracingToolset  # noqa: E402
from backend.deps import SolverDeps  # noqa: E402
from backend.plan import Plan  # noqa: E402
from backend.prompts import ChallengeMeta  # noqa: E402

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


def _toolset(**kwargs) -> TracingToolset:
    return TracingToolset(
        wrapped=None,  # type: ignore[arg-type]
        tracer=None,  # type: ignore[arg-type]
        loop_detector=None,  # type: ignore[arg-type]
        step_counter=[0],
        **kwargs,
    )


def test_meta() -> None:
    print("ChallengeMeta")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "metadata.yml"
        path.write_text("name: b-02\ncategory: web\nflag_count: 6\n", encoding="utf-8")
        check("flag_count parsed", ChallengeMeta.from_yaml(path).flag_count == 6)
        path.write_text("name: e1-01\ncategory: web\n", encoding="utf-8")
        check("defaults to 1", ChallengeMeta.from_yaml(path).flag_count == 1)


def _deps(flag_count: int) -> SolverDeps:
    return SolverDeps(
        sandbox=SimpleNamespace(),  # type: ignore[arg-type]
        ctfd=None,  # type: ignore[arg-type]
        challenge_dir="",
        challenge_name="b-02",
        workspace_dir="",
        use_vision=False,
        flag_count=flag_count,
        plan=Plan(),
    )


def test_stage_hint() -> None:
    print("stage_hint")
    toolset = _toolset()
    check("no flag -> silent", toolset.stage_hint(got_flag=False, total_flags=6) == "")
    check("single-flag task silent", toolset.stage_hint(got_flag=True, total_flags=1) == "")
    first = toolset.stage_hint(got_flag=True, total_flags=6)
    check("first of six fires", "阶段台账" in first)
    check("names the position", "1/6" in first)
    check("asks for evidence", "evidence" in first)
    check("asks for next hop", "下一跳" in first)
    check("asks to move the hypothesis", "hypothesis=" in first)
    check("gives a copy-paste call", "update_plan(evidence=" in first)
    check("arms the reminder", toolset._ledger_due > 0)
    for _ in range(4):
        toolset.stage_hint(got_flag=True, total_flags=6)
    check("counter tracks flags", toolset._flags_seen == 5)
    check("last flag silent", toolset.stage_hint(got_flag=True, total_flags=6) == "")
    check("counter still 6", toolset._flags_seen == 6)


def test_ledger_reminder() -> None:
    print("ledger reminder")
    toolset = _toolset()
    check("no reminder before a flag", toolset.ledger_reminder(50) == "")
    toolset.stage_hint(got_flag=True, total_flags=4, step=10)
    check("silent until the deadline", toolset.ledger_reminder(12) == "")
    nudge = toolset.ledger_reminder(13)
    check("fires after three steps", "台账未写" in nudge)
    check("fires only once", toolset.ledger_reminder(14) == "")


def test_tool_injection() -> None:
    print("submit_flag injection")

    async def _run(reply: str, flag_count: int) -> str:
        async def call(name: str, args: dict, ctx=None, tool=None) -> str:  # noqa: ARG001
            return reply

        toolset = _toolset()
        toolset.wrapped = SimpleNamespace(call_tool=call)  # type: ignore[assignment]
        events: list[str] = []
        toolset.tracer = SimpleNamespace(  # type: ignore[assignment]
            tool_call=lambda *a, **k: None,
            tool_result=lambda *a, **k: None,
            event=lambda name, **k: events.append(name),
        )
        toolset.loop_detector = SimpleNamespace(check=lambda *a, **k: None)  # type: ignore[assignment]
        deps = _deps(flag_count)
        ctx = SimpleNamespace(deps=deps)
        result = await toolset.call_tool(
            "submit_flag",
            {"flag": "flag{x}", "evidence": "e"},
            ctx,
            SimpleNamespace(name="submit_flag"),  # type: ignore[arg-type]
        )
        return result, events

    good, good_events = asyncio.run(_run('CORRECT — "flag{x}" 通过（+400 分，1/6 flags）', 6))
    check("hint attached after CORRECT", "阶段台账" in good)
    check("original result kept", good.startswith('CORRECT — "flag{x}"'))

    wrong, _ = asyncio.run(_run('INCORRECT — "flag{x}" 被判错（0/6）', 6))
    check("no hint after INCORRECT", "阶段台账" not in wrong)

    single, _ = asyncio.run(_run('CORRECT — "flag{x}" 通过', 1))
    check("no hint on single-flag task", "阶段台账" not in single)


def main() -> int:
    test_meta()
    test_stage_hint()
    test_ledger_reminder()
    test_tool_injection()
    print(f"\n{passed} passed, {len(failed)} failed")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
