"""Checks that a relay run gets the same thinking knob as a first-party run.

2026-11-19: three challenges spent 95%+ of a 12-minute budget inside thinking and
timed out (717s/719s wall clock vs 20.8s/38.2s of tool time).  The cause was in
``resolve_model_settings``: only ``provider == "deepseek"`` set
``openai_reasoning_effort``, so ``agw/...``, ``cssm/...`` and ``noxbin/...`` fell
into the default branch and reasoned at the provider's maximum.

Both relays that matter were probed directly: ``cssm`` and ``agw`` accept
``reasoning_effort`` in {default, off, minimal, low, medium, high, xhigh, max}
(``agw`` answers 400 with the list for an unknown level), and both return a
``reasoning_content`` field either way.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.models import (  # noqa: E402
    effort_from_spec,
    model_id_from_spec,
    resolve_model_settings,
)

CHECKS = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILURES.append(name)


def effort_of(spec: str) -> str | None:
    # ModelSettings is a TypedDict at runtime, so read it as a mapping.
    settings = resolve_model_settings(spec)
    return settings.get("openai_reasoning_effort")  # type: ignore[union-attr]


def main() -> int:
    check("a relay spec defaults to high", effort_of("agw/deepseek-v4.1-flash") == "high", str(effort_of("agw/deepseek-v4.1-flash")))
    check("a relay spec can pin low", effort_of("agw/deepseek-v4.1-flash/low") == "low")
    check("a relay spec can pin max", effort_of("cssm/deepseek-v4.1-flash/max") == "max")
    check("medium maps to high (provider has no medium)", effort_of("noxbin/deepseek-v4.1-flash/medium") == "high")
    check("first-party deepseek keeps its branch", effort_of("deepseek/deepseek-flash/low") == "low")

    check("the effort suffix is stripped from a relay model id", model_id_from_spec("agw/deepseek-v4.1-flash/low") == "deepseek-v4.1-flash")
    check("a two-part relay spec is untouched", model_id_from_spec("agw/deepseek-v4.1-flash") == "deepseek-v4.1-flash")
    check("a nested relay model id survives", model_id_from_spec("agw/qwen/qwen3-235b") == "qwen/qwen3-235b")

    check("effort_from_spec still only reads the third segment", effort_from_spec("agw/x/low") == "low")
    check("a non-effort third segment is not mistaken for one", effort_from_spec("agw/qwen/qwen3-235b") is None)

    check(
        "a non-deepseek relay model keeps the plain settings",
        effort_of("agw/gpt-5.4") is None,
        str(effort_of("agw/gpt-5.4")),
    )

    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
