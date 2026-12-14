"""Checks for T0 instrumentation and the narrow plan gate (A')."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.agents.solver import TracingToolset  # noqa: E402
from backend.metrics import RunMetrics, action_key  # noqa: E402
from backend.plan import Plan  # noqa: E402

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


def test_action_key() -> None:
    print("action_key")
    check("curl keeps verb", action_key("bash", {"command": "curl -s http://x/"}) == "bash:curl -s")
    check("cd prefix stripped", action_key("bash", {"command": "cd /tmp; id"}) == "bash:id")
    check("nav collapses", action_key("bash", {"command": "cd /challenge/workspace"}) == "bash:nav")
    check("ls -la is nav", action_key("bash", {"command": "ls -la"}) == "bash:nav")
    check("non-bash uses tool", action_key("submit_flag", {"flag": "x"}) == "submit_flag")
    check("bad args safe", action_key("bash", "not-a-dict") == "bash")


def test_metrics() -> None:
    print("RunMetrics")
    m = RunMetrics(window=4)
    for cmd in ("curl -s a", "curl -s b", "curl -s c", "nmap -sV x"):
        m.observe("bash", {"command": cmd})
    check("window full", len(m._actions) == 4)
    check("curl+s counted twice", m.fresh_ratio() == 0.5)
    check("repeat max", m.repeat_max() == 3)
    snap = m.snapshot(Plan(), step=7)
    check("snapshot has step", snap["step"] == 7)
    check("empty plan flagged", snap["has_plan"] is False)
    plan = Plan()
    plan.set_hypothesis("SQLi in login")
    plan.set_todos("[ ] try union")
    check("plan snapshot counts", m.snapshot(plan, step=8)["todos"] == 1)
    check("fresh ratio empty", RunMetrics().fresh_ratio() == 0.0)


def test_gate_scope() -> None:
    print("plan_gate")
    empty = Plan()
    off = _toolset(plan_guard="off")
    check("off never fires", off.plan_gate("bash", 99, empty) == (False, ""))

    shadow = _toolset(plan_guard="shadow", plan_guard_after=15)
    check("shadow reports would-fire", shadow.plan_gate("bash", 15, empty) == (True, ""))
    check("shadow only once", shadow.plan_gate("bash", 20, empty) == (False, ""))

    gate = _toolset(plan_guard="on", plan_guard_after=15)
    fired, message = gate.plan_gate("bash", 15, empty)
    check("on fires", fired and "计划闸门" in message)
    check("on only once", gate.plan_gate("bash", 30, empty) == (False, ""))

    early = _toolset(plan_guard="on", plan_guard_after=15)
    check("too early is silent", early.plan_gate("bash", 14, empty) == (False, ""))

    planned = _toolset(plan_guard="on", plan_guard_after=15)
    plan = Plan()
    plan.set_hypothesis("jwt alg confusion")
    check("planned run never blocked", planned.plan_gate("bash", 40, plan) == (False, ""))

    other = _toolset(plan_guard="on", plan_guard_after=15)
    check("submit_flag exempt", other.plan_gate("submit_flag", 40, empty) == (False, ""))
    check("update_plan exempt", other.plan_gate("update_plan", 40, empty) == (False, ""))


def test_call_tool_integration() -> None:
    print("call_tool")

    async def _run(guard: str, command: str) -> tuple[str, int, list[str]]:
        calls: list[str] = []

        async def call(name: str, args, ctx=None, tool=None):  # noqa: ARG001
            calls.append(name)
            return "ran"

        toolset = _toolset(plan_guard=guard, plan_guard_after=3)
        toolset.wrapped = SimpleNamespace(call_tool=call)  # type: ignore[assignment]
        events: list[str] = []
        toolset.tracer = SimpleNamespace(  # type: ignore[assignment]
            tool_call=lambda *a, **k: None,
            tool_result=lambda *a, **k: None,
            event=lambda name, **k: events.append(name),
        )
        toolset.loop_detector = SimpleNamespace(check=lambda *a, **k: None)  # type: ignore[assignment]
        toolset.metrics = RunMetrics()
        toolset.step_counter[0] = 3  # this call becomes step 4 (> 3)
        deps = SimpleNamespace(plan=Plan())
        result = await toolset.call_tool(
            "bash", {"command": "id"}, SimpleNamespace(deps=deps), SimpleNamespace(name="bash")
        )
        return str(result), len(calls), events

    result, ran, events = asyncio.run(_run("on", "id"))
    check("on blocks execution", ran == 0)
    check("gate text returned", "计划闸门" in result)
    check("tool_rejected event", "tool_rejected" in events)

    result, ran, events = asyncio.run(_run("shadow", "id"))
    check("shadow still executes", ran == 1 and result.startswith("ran"))
    check("shadow logs rejection", "tool_rejected" in events)

    result, ran, _ = asyncio.run(_run("off", "id"))
    check("off executes", ran == 1 and result.startswith("ran"))


def test_replan_on_incorrect() -> None:
    print("replan_hint")

    async def _run(guard: str, reply: str) -> tuple[str, list[str], Plan]:
        async def call(name: str, args, ctx=None, tool=None):  # noqa: ARG001
            return reply

        toolset = _toolset(plan_guard=guard, plan_guard_after=3)
        toolset.wrapped = SimpleNamespace(call_tool=call)  # type: ignore[assignment]
        events: list[str] = []
        toolset.tracer = SimpleNamespace(  # type: ignore[assignment]
            tool_call=lambda *a, **k: None,
            tool_result=lambda *a, **k: None,
            event=lambda name, **k: events.append(name),
        )
        toolset.loop_detector = SimpleNamespace(check=lambda *a, **k: None)  # type: ignore[assignment]
        toolset.metrics = RunMetrics()
        deps = SimpleNamespace(plan=Plan(hypothesis="admin 面板可以无认证访问"))
        res = await toolset.call_tool(
            "submit_flag",
            {"flag": "flag{guess}", "evidence": "saw it"},
            SimpleNamespace(deps=deps),
            SimpleNamespace(name="submit_flag"),
        )
        return str(res), events, deps.plan

    result, events, plan = asyncio.run(_run("shadow", "INCORRECT — not the flag"))
    check("shadow records trigger", "replan_required" in events)
    check("shadow writes ruled_out", any("INCORRECT" in item for item in plan.ruled_out))

    result, events, plan = asyncio.run(_run("on", "INCORRECT — not the flag"))
    check("on injects replan text", "需要重规划" in result)
    check("on records event", "replan_required" in events)

    result, events, plan = asyncio.run(_run("on", "CORRECT — +100 分"))
    check("correct does not trigger replan", "replan_required" not in events)


def main() -> int:
    test_action_key()
    test_metrics()
    test_gate_scope()
    test_call_tool_integration()
    test_replan_on_incorrect()
    print(f"\n{passed} passed, {len(failed)} failed")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
