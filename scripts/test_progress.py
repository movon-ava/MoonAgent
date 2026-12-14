"""Checks for progress / stall detection, verdict parsing and submit discipline."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import memory
from backend.progress import OutputLedger, ProgressTracker, digest
from backend.submit_guard import SubmitGuard
from backend.tools.flag import submit_flag
from backend.verdict import Verdict, classify

NAME = "_test_progress_demo"


# --------------------------------------------------------------------------- digest
def test_digest_ignores_formatting() -> None:
    a = "line one\nline two"
    b = "\x1b[31mline one\x1b[0m   \n\n  line two  \n"
    assert digest(a) == digest(b), "ANSI/spacing must not change the digest"
    assert digest(a) != digest("line one\nline three")
    assert digest("") == digest("   \n")
    print("digest ok")


# -------------------------------------------------------------------------- tracker
def test_tracker_counts_and_escalates() -> None:
    tracker = ProgressTracker(stall_limit=6, min_steps=3)
    assert tracker.observe("first") is True
    assert tracker.observe("first") is False
    assert tracker.stalled == 1
    assert tracker.notice() is None, "one repeated result is not a stall yet"

    assert tracker.observe("first") is False  # 2
    assert tracker.observe("first") is False  # 3
    first = tracker.notice()
    assert first is not None and "停滞检测" in first
    assert tracker.notice() is None, "a threshold fires once"

    for _ in range(3):
        tracker.observe("first")
    assert tracker.stalled == 6
    second = tracker.notice()
    assert second is not None and "加重" in second
    assert tracker.should_abort() is True
    assert tracker.best == 6

    # New information resets the counter and the notice ladder.
    assert tracker.observe("different") is True
    assert tracker.stalled == 0 and tracker.should_abort() is False
    print("tracker ok")


def test_away_steps_are_not_progress() -> None:
    """A shell step that never mentions the target cannot reset the stall."""
    tracker = ProgressTracker(stall_limit=0)
    assert tracker.observe("HTTP/1.1 403", away=True) is False
    assert tracker.observe("HTTP/1.1 403", away=True) is False
    assert tracker.observe("HTTP/1.1 403", away=True) is False
    assert tracker.away_streak == 3 and tracker.stalled == 0
    assert tracker.local_streak == 0, "away is not the same as busy locally"
    assert tracker.stall_kind == "away"
    # Three local steps are not yet a stall *message*: the away notice starts
    # at 8.  The generic "same output twice" text must never be sent here --
    # on 2026-11-19 it told a crypto run its fresh computation was a repeat.
    assert tracker.notice() is None
    for i in range(5):
        tracker.observe(f"fermat fail (200k) round {i}", away=True)
    assert tracker.away_streak == 8
    notice = tracker.notice()
    assert notice is not None and "未碰靶机" in notice, notice
    assert "输出" not in notice, "an away step is not an 'output repeats' stall"
    # A skill lookup / fetched page is neutral: it may well be the new idea.
    assert tracker.observe("doc: try a different param", away=False) is True
    assert tracker.stalled == 0
    # And a real target step still resets everything.
    tracker.observe("local only", target_side=False)
    tracker.observe("HTTP/1.1 200 target", target_side=True, away=False)
    assert tracker.local_streak == 0
    print("away steps ok")


def test_away_streak_has_a_wider_abort_bound() -> None:
    """Computing at home is work; it must not be cut at the stall limit.

    Regression for 2026-11-19: winxy-pistol (crypto, target present) spent its
    steps on local RSA derivations with fresh output every time, was labelled
    away, and the lane would have aborted at 18 mid-derivation.
    """
    tracker = ProgressTracker(stall_limit=18, min_steps=12)
    for i in range(25):
        tracker.observe(f"fermat fail (200k) round {i}", away=True)
    assert tracker.away_streak == 25
    assert tracker.should_abort() is False, "25 fresh home steps are not a loop"
    for i in range(5):
        tracker.observe(f"fermat fail (200k) round {25 + i}", away=True)
    assert tracker.should_abort() is True, "30 steps without touching the target is a loop"
    # A plain digest stall still aborts at the normal limit.
    plain = ProgressTracker(stall_limit=18, min_steps=12)
    for _ in range(25):
        plain.observe("same bytes", target_side=None)
    assert plain.stalled >= 18 and plain.should_abort() is True
    print("away abort bound ok")


def test_away_steps_do_not_charge_the_stall_counter() -> None:
    """Doing what the away notice asks must not be punished.

    Regression for 2026-11-19 (supervisor report): away steps used to increment
    ``stalled`` too, so after 19 local derivations the first real payload -- whose
    reply is a bare ``Wrong``, i.e. old news -- cleared ``away_streak`` and left
    ``stalled`` at 19, aborting the lane on the exact step the model finally
    talked to the target.
    """
    tracker = ProgressTracker(stall_limit=18, min_steps=12)
    for i in range(19):
        tracker.observe(f"fermat fail (200k) round {i}", away=True)
    assert tracker.stalled == 0, "away steps are not 'the output repeats'"
    assert tracker.away_streak == 19 and tracker.should_abort() is False
    tracker.observe("Wrong", target_side=True)
    assert tracker.away_streak == 0, "contact with the target ends the away chain"
    assert tracker.should_abort() is False, "one 'Wrong' reply must not abort the lane"
    # And a fresh-target run that then really spins still aborts on plain stalls.
    for _ in range(20):
        tracker.observe("Wrong", target_side=True)
    assert tracker.stalled >= 18 and tracker.should_abort() is True
    print("away does not charge the stall counter ok")


def test_stall_abort_wording_follows_the_kind() -> None:
    """An away abort must not report "0 steps without new information".

    Regression for 2026-11-19 (supervisor report, probe_progress5.py): after the
    counters were split, an away abort had ``stalled == 0`` while the exit text
    still read ``Stalled: 0 tool results in a row carried no new information``
    and the trace event carried no ``kind`` -- so the report explained nothing.
    """
    away = ProgressTracker(stall_limit=18, min_steps=12)
    for i in range(30):
        away.observe(f"fermat fail (200k) round {i}", away=True)
    assert away.should_abort() is True
    assert away.stall_kind == "away" and away.stalled == 0

    local = ProgressTracker(stall_limit=18, min_steps=12)
    for _ in range(18):
        local.observe("same bytes", target_side=False)
    assert local.stall_kind == "local"

    plain = ProgressTracker(stall_limit=18, min_steps=12)
    for _ in range(18):
        plain.observe("same bytes", target_side=None)
    assert plain.stall_kind == "stall"

    # Behaviour, not source text: the tracer regression that broke this path is
    # covered by scripts/test_trace_mask.py::check_event_kind.
    print("stall abort wording ok")


def test_tracker_reset_keeps_memory() -> None:
    tracker = ProgressTracker(stall_limit=0)
    tracker.observe("same")
    tracker.observe("same")
    tracker.reset()
    assert tracker.stalled == 0 and tracker.steps == 0
    # A bump must not make old output look new again.
    assert tracker.observe("same") is False
    assert tracker.should_abort() is False, "stall_limit=0 disables the hard stop"
    tracker.mark_progress()
    assert tracker.stalled == 0
    print("tracker reset ok")


# --------------------------------------------------------------------------- ledger
def test_ledger_grounding() -> None:
    ledger = OutputLedger(limit=20)
    assert ledger.seen("flag{abc}") is False
    ledger.record("banner: flag{abc}", source="target")
    assert ledger.seen("flag{abc}") is True
    assert ledger.seen("flag{ABC}") is True
    assert ledger.seen("flag{nope}") is False
    ledger.record("split  over lines", source="target")
    assert ledger.seen("split over lines") is True

    small = OutputLedger(limit=5)
    small.record("12345678")
    small.record("abc")
    assert small.seen("12345678") is False, "old output must be evicted"
    assert small.seen("abc") is True
    print("ledger ok")


# -------------------------------------------------------------------------- verdict
def test_verdict_table() -> None:
    cases = [
        ('CORRECT — "flag{x}" accepted.', Verdict.CORRECT),
        ("ALREADY SOLVED — flag already confirmed: flag{x}", Verdict.CORRECT),
        ('INCORRECT — "flag{x}" rejected.', Verdict.WRONG),
        # Swarm-side dedupe: never judged this time, so it must not burn the budget.
        ("INCORRECT — already tried this exact flag.", Verdict.BLOCKED),
        (
            "COOLDOWN — wait 30s before submitting again. You have 2 incorrect submissions.",
            Verdict.PAUSED,
        ),
        ("too many requests, slow down", Verdict.PAUSED),
        ("CAPPED — attempt limit reached on this challenge", Verdict.CAPPED),
        ("SUBMIT BLOCKED — 缺少证据", Verdict.BLOCKED),
        ("PRACTICE — already solved on the platform", Verdict.UNGRADED),
        ("Unknown status: weird", Verdict.UNGRADED),
        ("提交失败: timeout", Verdict.UNGRADED),
        ("submit_flag error: connection reset", Verdict.UNGRADED),
        ("UNGRADED — 提交通道出错（不是答案错误）：502 bad gateway", Verdict.UNGRADED),
    ]
    for text, expected in cases:
        got = classify(text)
        assert got is expected, f"{text!r} -> {got}, expected {expected}"
    assert classify("whatever", "correct") is Verdict.CORRECT
    assert classify("whatever", "incorrect") is Verdict.WRONG
    assert classify("whatever", "unknown") is Verdict.UNGRADED
    print("verdict ok")


# ---------------------------------------------------------------------------- guard
def test_guard_caps_guesses_not_grounded() -> None:
    guard = SubmitGuard(max_wrong=2, max_ungrounded=2)
    assert guard.check("flag{g1}") is None  # guess 1/2
    assert guard.check("flag{g2}") is None  # guess 2/2
    refused = guard.check("flag{g3}")
    assert refused is not None and "SUBMIT BLOCKED" in refused

    # Grounded values are never blocked: the real flag must always go through.
    guard.ledger.record("cat output: flag{real}  ", source="target")
    assert guard.check("flag{real}") is None

    # ...but only when the output came from the target: the agent's own local
    # echo must not launder a guess into a "grounded" value.
    guard.ledger.record("my own repro printed flag{selfmade}", source="local")
    assert guard.check("flag{selfmade}") is not None

    guard.note("flag{g1}", Verdict.WRONG)
    assert guard.wrong == 1
    dup = guard.check("flag{g1}")
    assert dup is not None and dup.startswith("SKIPPED")

    guard.note("flag{g2}", Verdict.UNGRADED)
    assert guard.wrong == 1, "a transport error must not count as a wrong answer"
    guard.note("flag{g2}", Verdict.PAUSED)
    assert guard.wrong == 1

    guard.note("flag{g2}", Verdict.WRONG)
    assert guard.wrong == 2
    assert guard.check("flag{never-seen}").startswith("SUBMIT BLOCKED")

    guard.note("x", Verdict.CAPPED)
    assert guard.capped is True and guard.check("anything").startswith("SUBMIT LIMIT")
    print("guard ok")


def test_guard_zero_means_unlimited() -> None:
    guard = SubmitGuard(max_wrong=0, max_ungrounded=0)
    for i in range(50):
        assert guard.check(f"flag{{guess{i}}}") is None
    print("guard unlimited ok")


def test_guard_reopens_review_on_new_evidence() -> None:
    """A refused *value* is only refused for the evidence that failed.

    2026-11-18: time-travel's correct flag was refused by the reviewer, then the
    solver produced a full derivation - and the retry was skipped because the
    lockout was keyed on the value alone. The message told it to strengthen the
    evidence, which was then ignored.
    """
    guard = SubmitGuard(max_wrong=6, max_ungrounded=5)
    value = "dice{derived_1234}"
    guard.reject_locally(value, "反汇编里看到一个像 flag 的串")
    assert guard.check(value, "反汇编里看到一个像 flag 的串").startswith("SKIPPED")
    # ...different evidence reopens the review
    assert guard.check(value, "逐块重算 det，i/t 表与目标串逐字符对齐") is None
    # ...but only VERIFY_RETRIES extra reviews, then the value is closed for good
    guard.reject_locally(value, "逐块重算 det，i/t 表与目标串逐字符对齐")
    assert guard.check(value, "第三次尝试的证据") is None
    guard.reject_locally(value, "第三次尝试的证据")
    assert guard.check(value, "第四次尝试的证据").startswith("SKIPPED")

    # A value that finally goes through is forgotten, so a later batch is clean.
    guard.clear_rejection(value)
    assert guard.check(value, "任意证据") is None

    # Whitespace/case do not count as new evidence.
    other = "flag{x}"
    guard.reject_locally(other, "cat /flag.txt  ->  flag{x}")
    assert guard.check(other, "cat /flag.txt -> flag{x}").startswith("SKIPPED")
    print("guard evidence-retry ok")


# --------------------------------------------------------------- submit_flag wiring
class _FakeDeps:
    def __init__(self, verdict: str = 'INCORRECT — "x" rejected.') -> None:
        self.challenge_name = NAME
        self.practice_mode = False
        self.confirmed_flag = None
        self.no_submit = False
        self.settings = SimpleNamespace(require_flag_evidence=False, evidence_gate="off")
        self.submit_guard = SubmitGuard(max_wrong=2, max_ungrounded=3)
        self.calls: list[str] = []
        self._verdict = verdict

        async def submit_fn(flag):
            self.calls.append(flag)
            return self._verdict, self._verdict.startswith("CORRECT")

        self.submit_fn = submit_fn


def _call(deps, flag: str) -> str:
    ctx = SimpleNamespace(deps=deps)
    return asyncio.run(submit_flag(ctx, flag))


def test_submit_flag_uses_guard_and_verdict() -> None:
    memory.clear(NAME)
    deps = _FakeDeps()
    out = _call(deps, "flag{guess}")
    assert out.startswith("INCORRECT") and deps.calls == ["flag{guess}"]

    # Second identical value: refused locally, the platform is never called.
    out = _call(deps, "flag{guess}")
    assert out.startswith("SKIPPED") and deps.calls == ["flag{guess}"]

    # A judged-wrong value is remembered for the next round.
    assert "rejected" in memory.digest(NAME)

    # A transport error is not a rejection.
    err = _FakeDeps(verdict="UNGRADED — 提交通道出错（不是答案错误）：timeout")
    out = _call(err, "flag{maybe-right}")
    assert "UNGRADED" in out
    assert err.submit_guard.wrong == 0
    assert "rejected" not in memory.digest(NAME) or "flag{maybe-right}" not in memory.digest(NAME)
    memory.clear(NAME)
    print("submit_flag wiring ok")


# ------------------------------------------------------------------- toolset wiring
class _FakeTracer:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def tool_call(self, *a, **k) -> None:
        pass

    def tool_result(self, *a, **k) -> None:
        pass

    def event(self, name: str, **kw) -> None:
        self.events.append((name, kw))


class _SameOutput:
    """A target that answers every differently-worded request identically."""

    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, name, args, ctx, tool):
        self.calls += 1
        return "HTTP/1.1 403 Forbidden\n\nforbidden"


class _FreshOutput:
    """An attachment-only challenge: local work that really does print new bytes."""

    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, name, args, ctx, tool):
        self.calls += 1
        return "\n".join(
            f"disasm {self.calls:03d}: mov eax, 0x{self.calls * 7919:04x}"
            for _ in range(6)
        )


def test_tracker_ignores_volatile_lines() -> None:
    tracker = ProgressTracker(stall_limit=6, min_steps=3)
    base = [
        "drwxr-xr-x 1 root root 4096 Nov 14 12:59 .",
        "-rw-r--r-- 1 root root 27 flag.txt",
        "total 4",
        "drwxrwxrwx 1 root root 4096 Nov 3 03:18 distfiles",
        "-rwxrwxrwx 1 root root 145 Nov 14 12:59 metadata.yml",
    ]
    assert tracker.observe("\n".join(base)) is True
    # Same listing, only the timestamp moved: that is not new information.
    assert tracker.observe("\n".join([base[0].replace("12:59", "13:04"), *base[1:]])) is False
    assert tracker.stalled == 1
    # A genuinely different file listing is.
    assert tracker.observe("\n".join([*base, "hidden.txt", "notes.md", "backup.zip"])) is True
    assert tracker.stalled == 0
    print("volatile lines ok")


def test_dry_run_repeat_is_skipped() -> None:
    deps = _FakeDeps()
    deps.no_submit = True
    first = _call(deps, "flag{dry}")
    assert first.startswith("DRY RUN")
    second = _call(deps, "flag{dry}")
    assert second.startswith("SKIPPED"), "a repeated dry-run submit must be refused locally"
    assert deps.calls == [], "no platform call in dry-run"
    third = _call(deps, "flag{other}")
    assert third.startswith("DRY RUN"), "a different value is still allowed"
    print("dry-run dedupe ok")


def _stall_toolset(plan, *, tracer=None, ledger=None, hosts=("challenge.example",), wrapped=None):
    from backend.agents.solver import TracingToolset
    from backend.loop_detect import LoopDetector

    tracer = tracer or _FakeTracer()
    ledger = ledger or OutputLedger()
    ts = TracingToolset(
        wrapped=wrapped or _SameOutput(),
        tracer=tracer,
        loop_detector=LoopDetector(),
        step_counter=[0],
        console=None,
        challenge="",
        think_chinese=False,
        progress=ProgressTracker(stall_limit=18),
        ledger=ledger,
        target_hosts=tuple(hosts),
    )
    ctx = SimpleNamespace(deps=SimpleNamespace(plan=plan, message_bus=None, model_spec=""))
    return ts, ctx, tracer, ledger


def test_toolset_injects_stall_notice() -> None:
    ts, ctx, tracer, ledger = _stall_toolset(None)

    async def go():
        outs = []
        for i in range(10):
            # Different command each time: the loop detector stays quiet, only
            # the output digest can notice that nothing is happening.
            outs.append(await ts.call_tool("bash", {"command": f"curl /a?v={i}"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert "未碰靶机" not in outs[6], "seven steps away from the target is not a stall yet"
    # Every command here addresses `/a` with no host, so each step ran away
    # from the target: eight of them in a row is the first away threshold.
    assert "未碰靶机" in outs[7], "eight shell steps that never touched the target must trigger"
    assert not any("输出" in out and "停滞检测" in out for out in outs), (
        "an away step must never be told its output repeats"
    )
    assert any(name == "stalled" for name, _ in tracer.events)
    assert ledger.seen("403 Forbidden"), "every tool result must reach the ledger"
    print("toolset stall wiring ok")


def test_toolset_reports_dead_end_to_plan() -> None:
    from backend.plan import Plan

    plan = Plan()
    plan.set_hypothesis("the /a endpoint accepts a query parameter")
    ts, ctx, tracer, _ = _stall_toolset(plan)

    async def go():
        for i in range(10):
            await ts.call_tool("bash", {"command": f"curl /a?v={i}"}, ctx, None)

    asyncio.run(go())
    assert plan.ruled_out, "a stall must be written into the plan as a dead end"
    assert "没有和靶机交互" in plan.ruled_out[-1], plan.ruled_out[-1]
    assert any(name == "plan_ruled_out" for name, _ in tracer.events)
    print("stall -> plan ok")


def test_attachment_challenge_is_not_a_stall() -> None:
    """No host to be away from: fresh local output must still count as progress.

    Regression for 2026-11-18: every bash step on a pure-attachment challenge
    (RE / forensics / crypto) was tagged ``away`` because there was no target
    host, so ``observe`` returned False unconditionally and the lane aborted at
    exactly 18 steps — four challenges timed out with 91 distinct outputs.
    """
    ts, ctx, tracer, _ = _stall_toolset(None, hosts=(), wrapped=_FreshOutput())

    async def go():
        outs = []
        for i in range(40):
            outs.append(await ts.call_tool("bash", {"command": f"./analyze {i}"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert not any("停滞检测" in out for out in outs), "new local output is progress, not a stall"
    assert ts.progress.stalled == 0 and ts.progress.away_streak == 0
    assert not any(name == "stalled" for name, _ in tracer.events)
    print("attachment stall regression ok")


def test_away_still_counts_when_a_target_exists() -> None:
    """With a host in play, ignoring it for 18 shell steps is still a stall."""
    ts, ctx, tracer, _ = _stall_toolset(None, hosts=("challenge.example",))

    async def go():
        outs = []
        for i in range(20):
            outs.append(await ts.call_tool("bash", {"command": f"strings ./bin | head -{i + 1}"}, ctx, None))
        return outs

    outs = asyncio.run(go())
    assert any("未碰靶机" in out for out in outs), "never touching the target is still a stall"
    assert not any("输出无新信息" in out for out in outs), (
        "these outputs are all fresh, so the false 'repeats' text must stay away"
    )
    assert ts.progress.away_streak > 0
    print("away stall preserved ok")


def test_stalled_lane_records_usage() -> None:
    """A lane cut by the stall watcher still reports the tokens it burned.

    Regression: ``abort_reason == "stalled"`` returned before the only
    ``cost_tracker.record`` + ``tracer.usage`` pair, so the trace had no usage
    event and every stalled lane looked free in the round total.  The normal
    exit must keep recording exactly once (the guard exists for that).
    """
    from types import SimpleNamespace as NS

    from backend.agents import solver as solver_mod
    from backend.config import Settings
    from backend.cost_tracker import CostTracker
    from backend.prompts import ChallengeMeta
    from backend.solver_base import GAVE_UP, STALLED

    class _TracerStub:
        def __init__(self, *a, **k) -> None:
            self.path = ""
            self.events: list[tuple[str, dict]] = []
            self.usage_events: list[tuple[int, int, int, float]] = []

        def usage(self, input_tokens, output_tokens, cache_read, cost_usd) -> None:
            self.usage_events.append((input_tokens, output_tokens, cache_read, cost_usd))

        def event(self, name, **kw) -> None:
            self.events.append((name, kw))

        def tool_call(self, *a, **k) -> None: ...
        def tool_result(self, *a, **k) -> None: ...
        def model_response(self, *a, **k) -> None: ...
        def thinking(self, *a, **k) -> None: ...
        def message(self, *a, **k) -> None: ...

    class _StallingAgent:
        """Consumes billed tokens, then never returns: the watcher cuts it."""

        async def run(self, prompt, **kwargs):
            usage = kwargs["usage"]
            usage.input_tokens = 1200
            usage.output_tokens = 300
            await asyncio.Event().wait()

    class _DoneAgent:
        async def run(self, prompt, **kwargs):
            usage = kwargs["usage"]
            usage.input_tokens = 500
            usage.output_tokens = 50
            return NS(
                all_messages=lambda: [],
                new_messages=lambda: [],
                output=None,
                usage=usage,
            )

    name = "_test_usage_lane"
    original_tracer = solver_mod.SolverTracer
    solver_mod.SolverTracer = _TracerStub
    try:
        tracker = CostTracker()
        solver = solver_mod.Solver(
            model_spec="deepseek/deepseek-v4.1-flash",
            challenge_dir=".",
            meta=ChallengeMeta(name=name, category="misc"),
            ctfd=None,
            cost_tracker=tracker,
            settings=Settings(),
        )
        solver._agent = _StallingAgent()
        solver.progress = ProgressTracker(stall_limit=1, min_steps=1)
        solver.progress.observe("same bytes")
        solver.progress.observe("same bytes")
        assert solver.progress.should_abort()

        result = asyncio.run(solver.run_until_done_or_gave_up())
        assert result.status == STALLED, result.status
        tracer = solver.tracer
        assert len(tracer.usage_events) == 1, tracer.usage_events
        assert tracer.usage_events[0][:2] == (1200, 300), tracer.usage_events
        spent = tracker.by_agent[solver.agent_name]
        assert spent.usage.input_tokens == 1200, spent.usage
        assert spent.usage.output_tokens == 300, spent.usage
        # The result must report the spend it just recorded, not the stale $0.
        assert result.cost_usd == tracker.by_agent[solver.agent_name].cost_usd

        # A normal exit is still recorded exactly once per run, and a second run
        # (a swarm bump) is new spend, not a duplicate of the first.
        solver._agent = _DoneAgent()
        again = asyncio.run(solver.run_until_done_or_gave_up())
        assert again.status == GAVE_UP, again.status
        assert len(tracer.usage_events) == 2, tracer.usage_events
        spent = tracker.by_agent[solver.agent_name]
        assert spent.usage.input_tokens == 1700, spent.usage
        assert spent.usage.output_tokens == 350, spent.usage
    finally:
        solver_mod.SolverTracer = original_tracer
        memory.clear(name)
    print("stalled lane usage ok")


def main() -> None:
    test_digest_ignores_formatting()
    test_tracker_counts_and_escalates()
    test_away_steps_are_not_progress()
    test_away_streak_has_a_wider_abort_bound()
    test_away_steps_do_not_charge_the_stall_counter()
    test_stall_abort_wording_follows_the_kind()
    test_tracker_reset_keeps_memory()
    test_ledger_grounding()
    test_verdict_table()
    test_guard_caps_guesses_not_grounded()
    test_guard_zero_means_unlimited()
    test_guard_reopens_review_on_new_evidence()
    test_tracker_ignores_volatile_lines()
    test_dry_run_repeat_is_skipped()
    test_submit_flag_uses_guard_and_verdict()
    test_toolset_injects_stall_notice()
    test_toolset_reports_dead_end_to_plan()
    test_attachment_challenge_is_not_a_stall()
    test_away_still_counts_when_a_target_exists()
    test_stalled_lane_records_usage()
    memory.clear(NAME)
    print("\nAll progress/verdict/guard checks passed.")


if __name__ == "__main__":
    main()
