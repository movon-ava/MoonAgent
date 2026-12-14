"""A relay that serves DeepSeek must be described as DeepSeek.

2026-11-18 10:06: the cssm relay answered every solver request with

    400 {"message": "Thinking mode does not support this tool_choice", ...}

because a custom provider was built with the *default* OpenAI profile.  Pydantic
AI resolves ``tool_choice`` to ``"required"`` whenever the agent allows no direct
text output, asks the profile whether that is supported, and — with the default
profile saying yes — sends it.  The official ``deepseek`` provider branch already
carried ``DEEPSEEK_PROFILE`` (``openai_supports_tool_choice_required=False``);
custom relays did not, so the whole batch burned nine rounds on 0 steps.

These checks pin both halves: the pure selector, and what a resolved model
actually advertises.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from backend.models import (  # noqa: E402
    DEEPSEEK_PROFILE,
    _relay_profile,
    resolve_model,
)

load_dotenv(ROOT / ".env")

CHECKS = 0


def check(name: str, condition: bool) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        print(f"FAIL {name}")
        raise SystemExit(1)


def main() -> int:
    check("deepseek model ids get the DeepSeek profile", _relay_profile("deepseek-v4.1-flash") is DEEPSEEK_PROFILE)
    check("the selector is case-insensitive", _relay_profile("DeepSeek-V4.1-Pro") is DEEPSEEK_PROFILE)
    check("other models keep the default profile", _relay_profile("glm-5.3") is None)
    check("an empty id is harmless", _relay_profile("") is None)

    from backend.config import Settings

    settings = Settings()
    for spec in ("cssm/deepseek-v4.1-flash", "agw/deepseek-v4.1-flash"):
        try:
            model = resolve_model(spec, settings)
        except ValueError as exc:  # provider not configured on this machine
            print(f"skip {spec}: {exc}")
            continue
        profile = model.profile
        check(f"{spec} refuses forced tool_choice", profile.openai_supports_tool_choice_required is False)
        check(f"{spec} reads reasoning from reasoning_content", profile.openai_chat_thinking_field == "reasoning_content")
        check(f"{spec} does not send thinking back", profile.openai_chat_send_back_thinking_parts is False)

    print(f"{CHECKS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
