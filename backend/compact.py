"""Anchor-style context rebuilding for long solver runs.

The default solver keeps the whole transcript and only trims it once it exceeds
``context_limit_chars`` (see ``Solver._compact_history``). That is cheap but it
means every model request re-reads every observation the run has ever produced,
and a single huge dump can push the useful evidence out of the window.

This module implements the alternative used by ctfy-agent / dsh style scaffolds:
before each model request, rebuild a *small* context

    [goal + current state]        <- first user prompt, plus plan/rejections
    [last N model turns]          <- verbatim recent work

where every retained observation is clipped head+tail. Nothing is summarized by
an LLM: state lives in ``deps.plan`` (hypothesis / ruled out / evidence / todos)
and in the submit guard (rejected flags), both of which the solver maintains
anyway, so the rebuild is free.
"""

from __future__ import annotations

from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolReturnPart,
    UserPromptPart,
)

STATE_MARK = "【上下文重建 / context rebuild】"

_HEAD_RATIO = 0.7


def _is_state_part(part: Any) -> bool:
    content = getattr(part, "content", None)
    return isinstance(content, str) and content.startswith(STATE_MARK)


def clip_observation(text: str, limit: int) -> str:
    """Keep both ends of a long observation: the tail usually holds the error."""
    if limit <= 0 or len(text) <= limit:
        return text
    head = int(limit * _HEAD_RATIO)
    tail = max(limit - head - 60, 0)
    omitted = len(text) - head - tail
    return (
        f"{text[:head]}\n[clipped — {len(text)} chars total, {omitted} omitted; "
        f"re-run with a narrower command if you need the middle]\n{text[-tail:] if tail else ''}"
    )


def build_state_text(deps: Any, extra: str = "") -> str:
    """The durable part of the run: what we believe, what is dead, what is left."""
    lines = [STATE_MARK, "Earlier turns were dropped to keep this request small. The state below is authoritative."]

    plan = getattr(deps, "plan", None)
    rendered = plan.render() if plan is not None else ""
    if rendered:
        lines.append(rendered)
    else:
        lines.append("PLAN: still empty — call update_plan with your hypothesis and next 2-4 steps.")

    guard = getattr(deps, "submit_guard", None)
    rejected = list(getattr(guard, "rejected", []) or [])
    if rejected:
        lines.append("REJECTED FLAGS (judged wrong — never submit again): " + " | ".join(rejected[-5:]))
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def _clip_returns(message: ModelMessage, obs_chars: int) -> ModelMessage:
    """Return a copy of ``message`` with long tool returns clipped."""
    if obs_chars <= 0 or not isinstance(message, ModelRequest):
        return message
    clipped = False
    parts = []
    for part in message.parts:
        if isinstance(part, ToolReturnPart) and isinstance(part.content, str) and len(part.content) > obs_chars:
            parts.append(
                ToolReturnPart(
                    tool_name=part.tool_name,
                    content=clip_observation(part.content, obs_chars),
                    tool_call_id=part.tool_call_id,
                    tool_kind=part.tool_kind,
                    metadata=part.metadata,
                )
            )
            clipped = True
        else:
            parts.append(part)
    if not clipped:
        return message
    return ModelRequest(parts=parts)


def _tail_start(messages: list[ModelMessage], window: int) -> int:
    """Index of the model turn that starts the retained window (0 = keep all)."""
    seen = 0
    for idx in range(len(messages) - 1, -1, -1):
        if isinstance(messages[idx], ModelResponse):
            seen += 1
            if seen == window:
                return idx
    return 0


def _earlier_user_notes(messages: list[ModelMessage], stop: int) -> str:
    """Hints and sibling insights arrive as user prompts; keep a short trace."""
    notes: list[str] = []
    for message in messages[:stop]:
        if not isinstance(message, ModelRequest):
            continue
        for part in message.parts:
            if not isinstance(part, UserPromptPart):
                continue
            text = part.content if isinstance(part.content, str) else ""
            if not text or _is_state_part(part):
                continue
            notes.append(text.strip()[:400])
    if not notes:
        return ""
    deduped = list(dict.fromkeys(notes[-2:]))
    return "EARLIER NOTES (hints / sibling insights): " + " || ".join(deduped)


def compact_messages(
    messages: list[ModelMessage],
    *,
    window: int,
    obs_chars: int,
    deps: Any = None,
) -> list[ModelMessage]:
    """Rebuild ``[goal + state] + last ``window`` turns``; no-op while the run is short."""
    if not messages or window <= 0:
        return messages
    if len(messages) <= window * 2 + 2:
        return messages
    tail_start = _tail_start(messages, window)
    if tail_start <= 1:
        return messages

    head = messages[0]
    head_parts = [p for p in getattr(head, "parts", []) if not _is_state_part(p)]
    state_text = build_state_text(deps, _earlier_user_notes(messages, tail_start))
    rebuilt_head = ModelRequest(parts=[*head_parts, UserPromptPart(content=state_text)])
    tail = [_clip_returns(m, obs_chars) for m in messages[tail_start:]]
    return [rebuilt_head, *tail]
