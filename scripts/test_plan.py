"""Offline checks for the solver plan (state, caps, rendering, tool wiring).

Run: python scripts/test_plan.py
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# The loop-break test triggers a real warning; keep the run output readable.
logging.getLogger("backend.agents.solver").setLevel(logging.CRITICAL)

from backend.deps import SolverDeps  # noqa: E402
from backend.plan import (  # noqa: E402
    MAX_EVIDENCE,
    MAX_RULED_OUT,
    MAX_TODOS,
    Plan,
    clean,
    split_items,
)
from backend.tools.plan_tool import update_plan  # noqa: E402


def _ctx(plan: Plan | None = None):
    deps = SimpleNamespace(plan=plan or Plan())
    return SimpleNamespace(deps=deps)


def test_hypothesis_and_dedupe() -> None:
    p = Plan()
    assert p.set_hypothesis("  admin   login  ") is True
    assert p.hypothesis == "admin login", "whitespace is collapsed"
    assert p.set_hypothesis("admin login") is False, "same hypothesis is not a revision"
    assert p.note_ruled_out("SQLi in /login") is True
    assert p.note_ruled_out("sqli  in /LOGIN") is False, "dedupe is case/space insensitive"
    assert len(p.ruled_out) == 1


def test_caps() -> None:
    p = Plan()
    for i in range(MAX_RULED_OUT + 6):
        p.note_ruled_out(f"dead end {i}")
    assert len(p.ruled_out) == MAX_RULED_OUT, "ruled_out stays bounded"
    assert p.ruled_out[-1] == "dead end 17", "newest dead end is kept"
    for i in range(MAX_EVIDENCE + 4):
        p.note_evidence(f"fact {i}")
    assert len(p.evidence) == MAX_EVIDENCE
    p.set_todos("\n".join(f"- item {i}" for i in range(MAX_TODOS + 5)))
    assert len(p.todos) == MAX_TODOS


def test_todos_mark_and_replace() -> None:
    p = Plan()
    assert p.set_todos("[ ] read app.py\n[x] list distfiles") is True
    assert p.todos == ["[ ] read app.py", "[x] list distfiles"]
    assert p.mark_todo_done("read app.py") is True
    assert p.todos[0] == "[x] read app.py"
    assert p.set_todos("[ ] read app.py\n[x] list distfiles") is True, "marking is a real change"
    assert p.todos[0] == "[ ] read app.py", "todos are replaced wholesale"


def test_render() -> None:
    p = Plan()
    assert p.render() == "", "empty plan renders nothing (no token cost)"
    p.set_hypothesis("null byte in email")
    p.note_ruled_out("SQLi")
    p.note_evidence("GET /mails.json -> 403")
    p.set_todos("[ ] register shadow account")
    text = p.render()
    assert "HYPOTHESIS: null byte in email" in text
    assert "RULED OUT (1" in text and "SQLi" in text
    assert "EVIDENCE:" in text and "/mails.json" in text
    assert "[ ] register shadow account" in text


def test_render_is_bounded() -> None:
    p = Plan()
    p.set_hypothesis("x" * 2000)
    for i in range(MAX_RULED_OUT):
        p.note_ruled_out(f"{i} " + "y" * 500)
    assert len(p.render()) <= 1400 + 40


def test_digest_is_one_line() -> None:
    p = Plan()
    p.set_hypothesis("timing oracle")
    p.note_ruled_out("SQLi\nsecond line")
    d = p.digest()
    assert "\n" not in d and "timing oracle" in d and "SQLi" in d


def test_split_items() -> None:
    assert split_items(None) == []
    assert split_items("a\nb; c\n\n d ") == ["a", "b", "c", "d"]
    assert clean("  a \n b  ") == "a b"


def test_tool_updates_and_reports() -> None:
    ctx = _ctx()

    async def go() -> str:
        first = await update_plan(
            ctx,
            hypothesis="shadow account via null byte",
            rule_out="SQLi in /login\nbrute-force 6-digit code",
            evidence="admin\\x00@account.local logs in",
            todos="[ ] check /export\n[ ] compare role in JWT",
        )
        again = await update_plan(ctx, rule_out="brute-force 6-digit code")
        return first + "\n===\n" + again

    out = asyncio.run(go())
    plan = ctx.deps.plan
    assert plan.hypothesis == "shadow account via null byte"
    assert len(plan.ruled_out) == 2
    assert len(plan.todos) == 2
    assert "plan updated: hypothesis, ruled_out, evidence, todos" in out
    # Re-adding a known dead end is a no-op: the model gets the plan back, not a lie.
    tail = out.split("===\n")[1]
    assert "plan updated" not in tail, "duplicate rule_out must not claim an update"
    assert "HYPOTHESIS:" in tail


def test_tool_empty_call_is_harmless() -> None:
    ctx = _ctx()

    async def go() -> str:
        return await update_plan(ctx)

    out = asyncio.run(go())
    assert "Plan is still empty" in out


def test_loop_break_records_dead_end() -> None:
    """The old behaviour deleted history; now the dead end must persist in the plan."""
    from backend.agents.solver import _describe_call, _loop_break_warning
    from backend.loop_detect import LOOP_WARNING_MESSAGE

    plan = Plan()
    plan.set_hypothesis("id=1 is admin")
    msg = _loop_break_warning(plan, "bash", {"command": "curl /api/user?id=1"})
    assert LOOP_WARNING_MESSAGE in msg
    assert "RULED OUT (1" in msg, "the looped call must be recorded"
    assert "curl /api/user?id=1" in msg
    assert "换一个不同的动作" in msg

    # A second identical break must not duplicate the entry.
    _loop_break_warning(plan, "bash", {"command": "curl /api/user?id=1"})
    assert len(plan.ruled_out) == 1

    # Without a plan the plain warning still works (defensive path).
    assert _loop_break_warning(None, "bash", {"command": "ls"}) == LOOP_WARNING_MESSAGE
    assert _describe_call("bash", {"command": "ls -la"}) == 'bash({"command": "ls -la"})'


class _FakeTracer:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def tool_call(self, *a, **k) -> None:
        pass

    def tool_result(self, *a, **k) -> None:
        pass

    def event(self, name: str, **kw) -> None:
        self.events.append((name, kw))


class _FakeWrapped:
    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, name, args, ctx, tool):
        self.calls += 1
        return f"result-{self.calls}"


def _toolset(plan: Plan | None, *, on_loop_break=None):
    from backend.agents.solver import TracingToolset
    from backend.loop_detect import LoopDetector

    tracer = _FakeTracer()
    deps = SimpleNamespace(plan=plan, message_bus=None, model_spec="")
    ctx = SimpleNamespace(deps=deps)
    ts = TracingToolset(
        wrapped=_FakeWrapped(),
        tracer=tracer,
        loop_detector=LoopDetector(),
        step_counter=[0],
        console=None,
        challenge="",
        think_chinese=False,
        on_loop_break=on_loop_break,
    )
    return ts, ctx, tracer


def test_plan_injected_every_five_steps() -> None:
    plan = Plan()
    plan.set_hypothesis("null byte in the reset query")
    plan.set_todos("[ ] dump /export response")
    ts, ctx, tracer = _toolset(plan)

    async def go():
        outs = []
        for i in range(6):
            outs.append(await ts.call_tool("bash", {"command": f"echo {i}"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert all("PLAN" not in o for o in outs[:4]), "steps 1-4 stay clean"
    assert "null byte in the reset query" in outs[4], "step 5 re-renders the plan"
    assert ("plan_injected", {"step": 5}) in tracer.events


def test_plan_nudge_when_empty() -> None:
    ts, ctx, tracer = _toolset(Plan())

    async def go():
        outs = []
        for i in range(10):
            outs.append(await ts.call_tool("bash", {"command": f"echo {i}"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert "update_plan" not in outs[4], "no nag on step 5"
    assert "还没调用 update_plan" in outs[9], "but a nudge by step 10"
    assert ("plan_nudge", {"step": 10}) in tracer.events


def test_loop_break_keeps_history() -> None:
    """A loop break must record a dead end and NOT call the destructive rollback."""
    plan = Plan()
    calls = {"rollbacks": 0}

    def rollback() -> None:
        calls["rollbacks"] += 1

    ts, ctx, tracer = _toolset(plan, on_loop_break=rollback)

    async def go():
        outs = []
        for _ in range(5):
            outs.append(await ts.call_tool("bash", {"command": "cat /etc/passwd"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert "result" in "".join(outs[:4]), "the first four calls really execute"
    assert "RULED OUT (1" in outs[4]
    assert "cat /etc/passwd" in outs[4]
    assert calls["rollbacks"] == 1, "the callback is now soft compaction"
    assert any(name == "plan_ruled_out" for name, _ in tracer.events)
    # The wrapped tool did not run the 5th time: the loop never reaches the sandbox.
    assert ts.wrapped.calls == 4


def test_deps_default_plan_is_isolated() -> None:
    def make():
        return SolverDeps(
            sandbox=None,  # type: ignore[arg-type]
            ctfd=None,  # type: ignore[arg-type]
            challenge_dir=".",
            challenge_name="c",
            workspace_dir="",
            use_vision=False,
        )

    a, b = make(), make()
    a.plan.set_hypothesis("only mine")
    assert b.plan.hypothesis == "", "each solver must get its own plan"


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
    print(f"ok — {len(tests)} plan checks passed")


if __name__ == "__main__":
    main()
