"""Check that trace files never keep raw flags or credentials.

Run with:  uv run python scripts/test_trace_mask.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.tracing import SolverTracer, mask_secrets  # noqa: E402

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
SK = "sk-test-0123456789abcdefghijkl"
AK = "ak_live_example_key_0001"
FLAG = "flag{deepseek_sandbox_ok_42}"


def check_mask_function() -> None:
    secret = f"key={SK} jwt={JWT} ak={AK} SessionStore=abc123def456ghi789 flag={{1}}"
    masked = mask_secrets(secret)
    assert SK not in masked, masked
    assert JWT not in masked, masked
    assert AK not in masked, masked
    assert "SessionStore=<token>" in masked, masked
    assert "sk-<api" not in masked  # sanity: pattern not mangled
    print("mask function ok")

    for raw in (FLAG, "DASCTF{abc123def456}", "moectf{中文flag内容}"):
        out = mask_secrets(raw)
        assert raw not in out, (raw, out)
        assert out.endswith("}") and "{" in out, out
    assert mask_secrets("no secrets here") == "no secrets here"
    assert mask_secrets("") == ""
    print("flag masking ok")


def check_tracer(tmp: Path) -> None:
    tracer = SolverTracer("mask-demo", "deepseek/deepseek-flash", log_dir=str(tmp))
    tracer.tool_call("bash", {"command": f"cat .env  # {SK}"}, step=1)
    tracer.tool_result("bash", f"FLAG={FLAG}\nSESSION={JWT}", step=1)
    tracer.event("note", flag=FLAG, nested={"token": AK}, items=[FLAG])
    tracer.usage(10, 5, 0, 0.0001)
    tracer.close()

    text = Path(tracer.path).read_text(encoding="utf-8")
    for secret in (SK, JWT, AK, "deepseek_sandbox_ok_42"):
        assert secret not in text, f"{secret!r} leaked into the trace"
    events = [json.loads(line) for line in text.splitlines() if line.strip()]
    assert [e["type"] for e in events] == ["tool_call", "tool_result", "note", "usage"], events
    assert events[0]["step"] == 1
    assert events[3]["cost_usd"] > 0, "numbers must survive masking"
    assert events[2]["items"][0] != FLAG and events[2]["nested"]["token"] != AK
    print("tracer masking ok")
    print("trace lines:", len(events))


def check_event_kind(tmp: Path) -> None:
    """A caller may pass ``kind=`` without colliding with the event type.

    Regression for 2026-11-19: ``tracer.event("stalled", ..., kind=kind)``
    raised ``TypeError: got multiple values for argument 'kind'`` at bind time,
    so the first stall aborted the lane instead of being recorded
    (trace-winxy-pistol-deepseek-v4.1-flash-20261119-124917.jsonl:28).
    """
    tracer = SolverTracer("kind-demo", "deepseek/deepseek-flash", log_dir=str(tmp), mask=False)
    tracer.event("stalled", step=7, count=18, tool="bash", kind="away")
    tracer.close()
    text = Path(tracer.path).read_text(encoding="utf-8")
    event = json.loads(text.splitlines()[0])
    assert event["type"] == "stalled", event
    assert event["kind"] == "away", event
    print("event kind ok")


def check_opt_out(tmp: Path) -> None:
    tracer = SolverTracer("mask-off", "deepseek/deepseek-flash", log_dir=str(tmp), mask=False)
    tracer.tool_result("bash", FLAG, step=1)
    tracer.close()
    text = Path(tracer.path).read_text(encoding="utf-8")
    assert FLAG in text, "mask=False must keep the raw text"
    print("opt-out ok")


def check_mask_before_truncate(tmp: Path) -> None:
    """A cut inside a flag body must still leave a masked flag.

    The audit found the reverse on 2026-11-13: a truncated thinking event kept
    the plaintext tail of a flag because masking ran *after* the slice.
    """
    flag = "moectf{Y0u_4re_a_2048_m4st3r!!!!}"
    # The flag straddles the 2 000-char cap, so only masking-first saves it.
    text = "a" * 1990 + " " + flag + "x" * 400
    tracer = SolverTracer("truncate-demo", "deepseek/deepseek-flash", log_dir=str(tmp))
    tracer.thinking(text)
    tracer.tool_call("bash", {"command": "cat /flag #" + "b" * 1990 + flag}, step=2)
    tracer.close()
    body = Path(tracer.path).read_text(encoding="utf-8")
    assert "Y0u_4re_a_2048" not in body, "the plaintext flag body survived truncation"
    assert "moectf{" in body, "the flag shape should still be visible"
    print("mask-before-truncate ok")


def check_thinking_window(tmp: Path) -> None:
    """The thinking window is configurable; the old hard-coded 2 000 cut reasoning."""
    tracer = SolverTracer("window-demo", "deepseek/deepseek-flash", log_dir=str(tmp), thinking_chars=5000)
    tracer.thinking("z" * 4000)
    tracer.close()
    events = [json.loads(line) for line in Path(tracer.path).read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(events[0]["text"]) == 4000, len(events[0]["text"])
    print("thinking window ok:", len(events[0]["text"]))


def check_tail_is_kept(tmp: Path) -> None:
    """A long block must keep its ending: that is where the conclusion lives.

    The 2026-11-19 batch had 15 truncated thinking blocks whose last visible
    words were "k0^e ≡ (v -" and "因为 " -- the model's verdict, its ruling on
    the current hypothesis and any flag it thought it had all sat in the part
    that was being thrown away.
    """
    tracer = SolverTracer("tail-demo", "deepseek/deepseek-flash", log_dir=str(tmp), thinking_chars=600)
    body = "HEAD-" + ("m" * 2000) + "-CONCLUSION"
    tracer.thinking(body)
    tracer.close()
    text = json.loads(Path(tracer.path).read_text(encoding="utf-8").splitlines()[0])["text"]
    assert text.startswith("HEAD-"), text[:40]
    assert text.endswith("-CONCLUSION"), text[-60:]
    assert "chars elided" in text, "a clipped block should say how much was dropped"
    assert len(text) < 800, len(text)
    print("tail kept ok")


def main() -> int:
    check_mask_function()
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        check_tracer(tmp)
        check_event_kind(tmp)
        check_opt_out(tmp)
        check_mask_before_truncate(tmp)
        check_thinking_window(tmp)
        check_tail_is_kept(tmp)
    print("ALL TRACE-MASK CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
