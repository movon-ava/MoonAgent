"""Checks for the opt-in minimal-context rebuild (backend/compact.py)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from backend.compact import STATE_MARK, clip_observation, compact_messages
from backend.plan import Plan
from backend.submit_guard import SubmitGuard


def _turn(i: int, output: str) -> list:
    call = ModelResponse(parts=[ToolCallPart(tool_name="bash", args={"command": f"cmd-{i}"}, tool_call_id=f"c{i}")])
    ret = ModelRequest(parts=[ToolReturnPart(tool_name="bash", content=output, tool_call_id=f"c{i}")])
    return [call, ret]


def _history(turns: int, tail_len: int = 40) -> list:
    messages = [ModelRequest(parts=[UserPromptPart(content="SOLVE THIS: target is http://x")])]
    for i in range(turns):
        messages += _turn(i, f"output-{i}-" + "z" * tail_len)
    return messages


def test_clip_observation_keeps_both_ends() -> None:
    text = "HEAD" + "m" * 5000 + "TAIL: error 403"
    clipped = clip_observation(text, 600)
    assert len(clipped) < 900
    assert clipped.startswith("HEAD")
    assert f"clipped — {len(text)} chars total" in clipped
    assert clipped.rstrip().endswith("TAIL: error 403")
    assert clip_observation("short", 600) == "short"
    print("clip ok")


def test_short_history_is_untouched() -> None:
    messages = _history(2)
    assert compact_messages(messages, window=6, obs_chars=3000) == messages
    print("short history ok")


def test_rebuilds_goal_state_and_window() -> None:
    plan = Plan()
    plan.set_hypothesis("null byte in reset flow")
    plan.note_ruled_out("mails.json is 403")
    plan.set_todos("[x] enumerate routes\n[ ] dump export")
    deps = SimpleNamespace(plan=plan, submit_guard=SubmitGuard())

    messages = _history(10)
    rebuilt = compact_messages(messages, window=3, obs_chars=3000, deps=deps)

    assert len(rebuilt) == 1 + 3 * 2, "goal + three turns"
    head = rebuilt[0]
    assert isinstance(head, ModelRequest)
    assert "SOLVE THIS" in head.parts[0].content, "the original goal must survive"
    state = head.parts[-1].content
    assert state.startswith(STATE_MARK)
    assert "HYPOTHESIS: null byte in reset flow" in state
    assert "mails.json is 403" in state
    assert "[x] enumerate routes" in state
    # The retained window is the newest one.
    assert rebuilt[-1].parts[0].content.startswith("output-9-")
    print("rebuild ok")


def test_rebuild_clips_long_observations() -> None:
    deps = SimpleNamespace(plan=Plan(), submit_guard=SubmitGuard())
    messages = _history(8, tail_len=4000)
    rebuilt = compact_messages(messages, window=2, obs_chars=500, deps=deps)
    content = rebuilt[-1].parts[0].content
    assert len(content) < 900
    assert "clipped" in content
    assert content.startswith("output-7-"), "head kept"
    print("clip in rebuild ok")


def test_earlier_hints_survive() -> None:
    deps = SimpleNamespace(plan=Plan(), submit_guard=SubmitGuard())
    messages = _history(9)
    messages.insert(2, ModelRequest(parts=[UserPromptPart(content="Hint from operator: check /forgot email[]")]))
    rebuilt = compact_messages(messages, window=2, obs_chars=3000, deps=deps)
    state = rebuilt[0].parts[-1].content
    assert "EARLIER NOTES" in state
    assert "/forgot email[]" in state
    print("hint retention ok")


def test_state_reports_rejected_flags() -> None:
    guard = SubmitGuard(max_wrong=5)
    guard.note("flag{deadbeef}", __import__("backend.verdict", fromlist=["Verdict"]).Verdict.WRONG)
    deps = SimpleNamespace(plan=Plan(), submit_guard=guard)
    state = compact_messages(_history(10), window=2, obs_chars=100, deps=deps)[0].parts[-1].content
    assert "REJECTED FLAGS" in state and "flag{deadbeef}" in state
    print("rejected flags ok")


def test_rebuild_is_idempotent() -> None:
    deps = SimpleNamespace(plan=Plan(), submit_guard=SubmitGuard())
    once = compact_messages(_history(10), window=2, obs_chars=300, deps=deps)
    twice = compact_messages(once, window=2, obs_chars=300, deps=deps)
    assert len(twice) == len(once), "a rebuilt list must not shrink again"
    assert sum(1 for p in twice[0].parts if getattr(p, "content", "").startswith(STATE_MARK)) == 1
    print("idempotent ok")


def main() -> None:
    test_clip_observation_keeps_both_ends()
    test_short_history_is_untouched()
    test_rebuilds_goal_state_and_window()
    test_rebuild_clips_long_observations()
    test_earlier_hints_survive()
    test_state_reports_rejected_flags()
    test_rebuild_is_idempotent()
    print("\nAll compact-context checks passed.")


if __name__ == "__main__":
    main()
