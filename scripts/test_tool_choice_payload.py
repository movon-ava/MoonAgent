"""Pin the wire format: a DeepSeek relay must never be sent tool_choice=required.

The 2026-11-18 morning batch lost nine rounds because the payload carried
``tool_choice: "required"`` and the relay answers that with

    400 {"message": "Thinking mode does not support this tool_choice"}

Pydantic AI resolves ``tool_choice`` to ``required`` whenever the agent forbids
direct text output (our solver uses ``output_type=FlagFound``, so it does), and
only the model profile can downgrade it.  Profiling the relay model therefore is
not cosmetic: it decides the request body.

This test runs the real Agent against a loopback OpenAI-compatible stub and
inspects the JSON that would have gone over the wire.
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic import BaseModel  # noqa: E402
from pydantic_ai import Agent  # noqa: E402
from pydantic_ai.models.openai import OpenAIModel  # noqa: E402

from backend.models import DEEPSEEK_PROFILE, _openai_provider  # noqa: E402

CHECKS = 0
BODIES: list[dict] = []


def check(name: str, condition: bool) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        print(f"FAIL {name}")
        raise SystemExit(1)


class _Stub(BaseHTTPRequestHandler):
    """Answer every request with a tool call, so the loop keeps going."""

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        length = int(self.headers.get("content-length") or 0)
        BODIES.append(json.loads(self.rfile.read(length) or b"{}"))
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "echo", "arguments": json.dumps({"text": "SMOKE"})},
                }
            ],
        }
        payload = {
            "id": "stub",
            "object": "chat.completion",
            "created": 0,
            "model": "stub",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


class _Answer(BaseModel):
    flag: str


def _capture(profile) -> dict:
    """Run one agent turn against the stub and return the outgoing payload."""
    server = HTTPServer(("127.0.0.1", 0), _Stub)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    BODIES.clear()
    try:
        model = OpenAIModel(
            "deepseek-v4.1-flash",
            provider=_openai_provider(f"http://127.0.0.1:{port}", "test-key", "trust"),
            profile=profile,
        )
        agent = Agent(model, output_type=_Answer, system_prompt="terse")

        @agent.tool_plain
        def echo(text: str) -> str:
            """Echo text back."""
            return text

        try:
            agent.run_sync("call echo", usage_limits=_one_request())
        except Exception as exc:  # noqa: BLE001 - stopped on purpose, see above
            print(f"  (run stopped after one request: {type(exc).__name__})")
    finally:
        server.shutdown()
        server.server_close()
    check("the payload was captured", bool(BODIES))
    return BODIES[0]


def _one_request():
    from pydantic_ai.usage import UsageLimits

    return UsageLimits(request_limit=1)


def main() -> int:
    profiled = _capture(DEEPSEEK_PROFILE)
    check("a DeepSeek relay is sent tool_choice=auto", profiled.get("tool_choice") == "auto")

    unprofiled = _capture(None)
    check(
        "without the profile the same agent would force a tool (the bug)",
        unprofiled.get("tool_choice") == "required",
    )

    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
