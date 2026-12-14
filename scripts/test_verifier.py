"""Checks for the evidence gate (independent reviewer) and budget checkpoints.

The two behaviours under test:

1. A flag value that no tool ever printed is a *claim*. Before it reaches the
   platform it is reviewed by a tool-less second model pass (``backend/verifier``)
   and refused when the evidence cannot reproduce it — no judging attempt spent.
2. At fixed fractions of the wall-clock budget the solver is told what is left
   and forced to justify (or abandon) its current hypothesis.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import deadline, memory, verifier  # noqa: E402
from backend.progress import OutputLedger  # noqa: E402
from backend.submit_guard import SubmitGuard  # noqa: E402
from backend.tools.flag import submit_flag  # noqa: E402

NAME = "_test_verifier_demo"


# ------------------------------------------------------------------ reviewer unit
def test_prompt_marks_observations_untrusted() -> None:
    text = verifier.build_prompt(
        "flag{abc}",
        "cat flag.txt 输出 flag{abc}",
        plan_text="HYPOTHESIS: 读文件",
        observations=["HTTP/1.1 200 OK\nflag{abc}"],
        challenge=NAME,
    )
    assert "flag{abc}" in text and "cat flag.txt" in text
    assert "不可信数据" in text, "observations must be labelled as untrusted data"
    assert "HYPOTHESIS" in text
    print("verifier prompt ok")


def test_verify_fails_open() -> None:
    async def boom(settings, prompt):
        raise RuntimeError("gateway down")

    review = asyncio.run(verifier.verify(None, flag="flag{x}", evidence="e", runner=boom))
    assert review.confirmed is True, "a broken reviewer must not block a submission"
    assert review.ran is False and "不可用" in review.reason
    print("verifier fail-open ok")


def test_verify_passes_through_verdict() -> None:
    async def reject(settings, prompt):
        return verifier.ClaimReview(confirmed=False, reason="证据无法复现")

    async def accept(settings, prompt):
        return verifier.ClaimReview(confirmed=True, reason="命令输出里有它")

    bad = asyncio.run(verifier.verify(None, flag="f", evidence="e", runner=reject))
    good = asyncio.run(verifier.verify(None, flag="f", evidence="e", runner=accept))
    assert bad.confirmed is False and bad.reason == "证据无法复现"
    assert good.confirmed is True
    print("verifier verdict ok")


# --------------------------------------------------------------- submit_flag wiring
class FakeDeps:
    def __init__(self, gate: str = "auto") -> None:
        self.challenge_name = NAME
        self.practice_mode = False
        self.confirmed_flag = None
        self.no_submit = False
        self.settings = SimpleNamespace(require_flag_evidence=False, evidence_gate=gate)
        self.submit_guard = SubmitGuard(max_wrong=5, max_ungrounded=5)
        self.plan = None
        self.calls: list[str] = []

        async def submit_fn(flag):
            self.calls.append(flag)
            return "CORRECT — accepted.", True

        self.submit_fn = submit_fn


def call(deps, flag, evidence="") -> str:
    return asyncio.run(submit_flag(SimpleNamespace(deps=deps), flag, evidence))


def with_reviewer(confirmed: bool, reason: str = "测试用复核意见"):
    """Patch the reviewer for the duration of one check; returns the call log."""
    seen: list[dict] = []
    original = verifier.verify

    async def fake(settings, **kw):
        seen.append(kw)
        return verifier.Review(confirmed=confirmed, reason=reason)

    verifier.verify = fake
    return seen, original


def test_ungrounded_claim_is_reviewed_then_refused() -> None:
    memory.clear(NAME)
    deps = FakeDeps()
    seen, original = with_reviewer(False, "证据里没有能复现该值的命令")
    try:
        out = call(deps, "flag{guess}", "我觉得应该是这个")
        assert out.startswith("SUBMIT BLOCKED") and "独立复核" in out, out
        assert "证据里没有能复现该值的命令" in out
        assert deps.calls == [], "a refused claim must never reach the platform"
        assert "flag{guess}" in deps.submit_guard.verifier_rejected
        assert seen and seen[0]["flag"] == "flag{guess}"
        # Same value, same evidence: refused locally, the reviewer is not asked.
        out2 = call(deps, "flag{guess}", "我觉得应该是这个")
        assert out2.startswith("SKIPPED") and deps.calls == []
        assert len(seen) == 1, "the same evidence must not buy another review"
        # Same value, *new* evidence: the claim deserves another look, otherwise
        # a solver that finally reproduces the value can never submit it.
        out3 = call(deps, "flag{guess}", "反汇编 0x1140 的逐字节比较循环与该值一致")
        assert out3.startswith("SUBMIT BLOCKED"), out3
        assert len(seen) == 2 and seen[-1]["flag"] == "flag{guess}", "new evidence must reach the reviewer"
        # But the retries are bounded: two extra reviews, then the value closes.
        call(deps, "flag{guess}", "再用 Fraction 独立复算一遍，结果相同")
        call(deps, "flag{guess}", "换一种消元顺序重算，仍然相同")
        before = len(seen)
        out6 = call(deps, "flag{guess}", "第四份证据：这次是符号执行")
        assert out6.startswith("SKIPPED"), out6
        assert len(seen) == before, "the retry cap must stop asking"
    finally:
        verifier.verify = original
    print("ungrounded claim refused ok")


def test_grounded_value_skips_review() -> None:
    deps = FakeDeps()
    deps.submit_guard.ledger.record("cat flag.txt -> flag{real}", source="target")
    seen, original = with_reviewer(False, "should not be consulted")
    try:
        out = call(deps, "flag{real}", "cat flag.txt 的输出")
    finally:
        verifier.verify = original
    assert out.startswith("CORRECT") and deps.calls == ["flag{real}"]
    assert seen == [], "a value a tool printed is already evidence; do not spend a call"
    print("grounded value skips review ok")


def test_gate_modes() -> None:
    deps = FakeDeps(gate="off")
    seen, original = with_reviewer(False)
    try:
        out = call(deps, "flag{off}", "未复核")
    finally:
        verifier.verify = original
    assert out.startswith("CORRECT") and seen == [], "off means never review"

    deps2 = FakeDeps(gate="always")
    deps2.submit_guard.ledger.record("flag{seen}", source="target")
    seen2, original = with_reviewer(True, "ok")
    try:
        out2 = call(deps2, "flag{seen}", "always 模式也复核")
    finally:
        verifier.verify = original
    assert out2.startswith("CORRECT") and len(seen2) == 1, "always reviews grounded too"
    print("gate modes ok")


# ------------------------------------------------------------------ budget checkpoints
class _FakeTracer:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def tool_call(self, *a, **k) -> None:
        pass

    def tool_result(self, *a, **k) -> None:
        pass

    def event(self, name: str, **kw) -> None:
        self.events.append((name, kw))


class _OkTool:
    async def call_tool(self, name, args, ctx, tool):
        return "HTTP/1.1 200 OK\nok"


def _budget_toolset(marks: tuple[float, ...]):
    from backend.agents.solver import TracingToolset
    from backend.loop_detect import LoopDetector

    tracer = _FakeTracer()
    ts = TracingToolset(
        wrapped=_OkTool(),
        tracer=tracer,
        loop_detector=LoopDetector(),
        step_counter=[0],
        console=None,
        challenge="",
        think_chinese=False,
        ledger=OutputLedger(),
        budget_marks=marks,
    )
    ctx = SimpleNamespace(deps=SimpleNamespace(plan=None, message_bus=None, model_spec=""))
    return ts, ctx, tracer


def test_budget_checkpoints_fire_once() -> None:
    ts, _, _ = _budget_toolset((0.5, 0.8))
    assert ts.budget_message() is None, "no budget set → no checkpoint"

    deadline.set_budget(1000)
    try:
        assert ts.budget_message() is None, "0% spent → nothing to say"

        deadline._START -= 520  # pretend 52% is spent
        first = ts.budget_message()
        assert first is not None and "预算过半" in first[0], first
        assert first[1] >= 0.5
        assert ts.budget_message() is None, "each mark fires exactly once"

        deadline._START -= 300  # ~82% spent
        second = ts.budget_message()
        assert second is not None and "预算告急" in second[0], second
        assert ts.budget_message() is None
    finally:
        deadline.clear()
    print("budget checkpoints ok")


def test_budget_notice_reaches_the_model() -> None:
    ts, ctx, tracer = _budget_toolset((0.5,))
    deadline.set_budget(1000)
    try:
        deadline._START -= 600
        out = asyncio.run(ts.call_tool("bash", {"command": "ls"}, ctx, SimpleNamespace()))
        assert "预算过半" in str(out), "the checkpoint must ride on the tool result"
        names = [name for name, _ in tracer.events]
        assert "budget_checkpoint" in names
    finally:
        deadline.clear()
    print("budget notice injected ok")


def main() -> None:
    # Keep the notebook out of the live tree: a self-check that runs mid-batch
    # must not hand a fake challenge's notes to the solver that is working.
    with tempfile.TemporaryDirectory() as tmp:
        memory.MEM_DIR = Path(tmp) / "memory"
        memory.ARCHIVE_DIR = memory.MEM_DIR / "_archive"
        memory.BATCH_MARKER = memory.MEM_DIR / ".batch"
        memory.MEM_DIR.mkdir(parents=True, exist_ok=True)
        test_prompt_marks_observations_untrusted()
        test_verify_fails_open()
        test_verify_passes_through_verdict()
        test_ungrounded_claim_is_reviewed_then_refused()
        test_grounded_value_skips_review()
        test_gate_modes()
        test_budget_checkpoints_fire_once()
        test_budget_notice_reaches_the_model()
        memory.clear(NAME)
    print("\nAll verifier/budget checks passed.")


if __name__ == "__main__":
    main()
