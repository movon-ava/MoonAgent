"""Per-tool-call JSONL event tracing — one file per solver, streamable via tail -f."""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# Secrets that regularly show up in tool output (`cat .env`, `env`, JWT in
# localStorage) are masked before they hit the log, which otherwise keeps live
# credentials in plain text for as long as the trace is kept.
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{6,}")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}")
_AK_RE = re.compile(r"\bak_[A-Za-z0-9_\-]{6,}")
_SESSION_RE = re.compile(r"SessionStore=[A-Za-z0-9_\-%.]{12,}")
_FLAG_RE = re.compile(r"([A-Za-z][A-Za-z0-9_+.\-]{0,15})\{([^\n{}]{4,200}?)\}")

# Tool results are the evidence an audit later has to lean on, so they are kept
# far longer than the model-facing excerpts: a 2 000-char cap silently cut proof
# out of four submissions during the 2026-11-16 audit. Narration stays short.
MAX_RESULT_CHARS = int(os.environ.get("CTF_TRACE_RESULT_CHARS", "32000"))

#: Masking must happen *before* truncation. The older order (slice, then mask in
#: ``_write``) let a flag through whenever the cut landed inside its body - the
#: audit reproduced it on 2026-11-13: a masked ``moectf{Y0u_…owhu}`` was followed
#: by the plaintext ``moectf{Y0u_4re_a_2048_m4st3r!!!!`` in the same thinking
#: event, because the closing brace fell outside the 2 000-char window.
DEFAULT_THINKING_CHARS = 12_000


def _mask_flag(match: re.Match[str]) -> str:
    prefix, body = match.group(1), match.group(2)
    kept = body[:2] if len(body) <= 6 else f"{body[:4]}…{body[-4:]}"
    return f"{prefix}{{{kept}}}"


def mask_secrets(text: str) -> str:
    """Mask flags, API keys and session tokens in one string."""
    if not text:
        return text
    text = _JWT_RE.sub("<jwt>", text)
    text = _SK_RE.sub("<api-key>", text)
    text = _AK_RE.sub("<access-key>", text)
    text = _SESSION_RE.sub("SessionStore=<token>", text)
    return _FLAG_RE.sub(_mask_flag, text)


def _mask_value(value):
    if isinstance(value, str):
        return mask_secrets(value)
    if isinstance(value, list):
        return [_mask_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask_value(item) for key, item in value.items()}
    return value


def _sanitize(s: str) -> str:
    return s.replace("/", "_").replace(" ", "_")


class SolverTracer:
    """Append-only JSONL event tracer. Flushes every write for tail -f streaming."""

    def __init__(
        self,
        challenge_name: str,
        model_id: str,
        log_dir: str = "logs",
        mask: bool = True,
        thinking_chars: int = DEFAULT_THINKING_CHARS,
    ) -> None:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        self.path = str(Path(log_dir) / f"trace-{_sanitize(challenge_name)}-{_sanitize(model_id)}-{ts}.jsonl")
        self.mask = mask
        self.thinking_chars = max(500, int(thinking_chars or DEFAULT_THINKING_CHARS))
        self._fh = open(self.path, "a", encoding="utf-8", errors="replace")
        atexit.register(self._close)

    def close(self) -> None:
        """Explicitly close the trace file. Safe to call multiple times."""
        if not self._fh.closed:
            try:
                self._fh.close()
            except Exception:
                logger.debug("suppressed exception", exc_info=True)

    _close = close  # atexit compat

    def _write(self, event: dict) -> None:
        if self._fh.closed:
            return
        try:
            payload = {"ts": time.time(), **event}
            if self.mask:
                payload = _mask_value(payload)
            self._fh.write(json.dumps(payload) + "\n")
            self._fh.flush()
        except Exception:
            logger.debug("suppressed exception", exc_info=True)

    def _clip(self, text: str, limit: int) -> str:
        """Mask first, then shorten, so a truncated flag is still a masked flag.

        ``mask=False`` (CTF_TRACE_MASK=0) keeps the raw text on purpose: it is
        a debugging escape hatch, and it stays a truncate-only path.

        Long text keeps its head **and its tail**. Keeping only the head cut the
        end of every long reasoning block, which is exactly where the model
        states its conclusion, its verdict on the current hypothesis, or the flag
        it thinks it derived — the 2026-11-19 batch had 15 truncated thinking
        blocks ending mid-sentence ("k0^e ≡ (v -", "因为 "), and the CoT audit
        could not see any of those endings.
        """
        raw = str(text or "")
        clipped = mask_secrets(raw) if self.mask else raw
        limit = max(0, limit)
        if limit <= 0 or len(clipped) <= limit:
            return clipped
        if limit < 120:
            return clipped[:limit]
        head = (limit * 2) // 3
        tail = limit - head
        dropped = len(clipped) - head - tail
        return f"{clipped[:head]}\n… [{dropped} chars elided] …\n{clipped[-tail:]}"

    def tool_call(self, tool_name: str, args: dict | str, step: int) -> None:
        args_str = args if isinstance(args, str) else json.dumps(args)
        self._write({"type": "tool_call", "tool": tool_name, "args": self._clip(args_str, 2000), "step": step})

    def tool_result(self, tool_name: str, result: str, step: int) -> None:
        self._write({"type": "tool_result", "tool": tool_name, "result": self._clip(result, MAX_RESULT_CHARS),
                      "step": step, "chars": len(result)})

    def model_response(self, text: str, step: int, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self._write({"type": "model_response", "text": self._clip(text, 1000), "step": step,
                      "input_tokens": input_tokens, "output_tokens": output_tokens})

    def thinking(self, text: str) -> None:
        """Model reasoning snippet (DeepSeek thinking) — useful for later review."""
        self._write({"type": "thinking", "text": self._clip(text, self.thinking_chars)})

    def message(self, text: str) -> None:
        """Model narration (assistant text part)."""
        self._write({"type": "message", "text": self._clip(text, 2000)})

    def usage(self, input_tokens: int, output_tokens: int, cache_read: int, cost_usd: float) -> None:
        self._write({"type": "usage", "input_tokens": input_tokens, "output_tokens": output_tokens,
                      "cache_read_tokens": cache_read, "cost_usd": round(cost_usd, 6)})

    def event(self, event_type: str, **kwargs) -> None:
        # The parameter must not be named ``kind``: callers legitimately pass a
        # ``kind=`` payload (the stall event records which counter fired), and a
        # parameter named ``kind`` made that call raise TypeError at bind time.
        self._write({"type": event_type, **kwargs})
