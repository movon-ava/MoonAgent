#!/usr/bin/env python3
"""benchguard 测试：官方计费 provider 在跑批里必须被拒，中转放行。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.benchguard import (  # noqa: E402
    ALLOW_ENV,
    is_official,
    provider_of,
    require_relay,
)

CHECKS = 0
FAILS: list[str] = []


def check(name: str, cond: bool) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(name)


def refused(spec: str, where: str = "test") -> bool:
    try:
        require_relay(spec, where=where)
    except SystemExit:
        return True
    return False


def main() -> int:
    check("provider_of agw", provider_of("agw/deepseek-v4.1-flash") == "agw")
    check("provider_of deepseek", provider_of("deepseek/deepseek-flash") == "deepseek")
    check("empty spec not official", is_official("") is False)

    # 官方 provider 必须被拒
    for spec in (
        "deepseek/deepseek-flash",
        "deepseek/deepseek-v4-pro",
        "openai/gpt-5.6",
        "anthropic/claude-sonnet-4",
        "gemini/gemini-2.5-pro",
    ):
        check(f"refuse {spec}", refused(spec))

    # 中转放行
    for spec in (
        "agw/deepseek-v4.1-flash",
        "noxbin/deepseek-v4.1-flash",
        "noxbin-gpt/gpt-5.6",
        "cssm/deepseek-v4.1-flash",
        "1111/anything",
        "",
    ):
        check(f"allow {spec}", not refused(spec))

    # 显式放行开关
    os.environ[ALLOW_ENV] = "1"
    try:
        check("allow deepseek with CTF_ALLOW_OFFICIAL_RUNS=1", not refused("deepseek/deepseek-flash"))
        check("returns spec unchanged", require_relay("deepseek/deepseek-flash") == "deepseek/deepseek-flash")
    finally:
        os.environ.pop(ALLOW_ENV, None)

    # 默认配置必须是中转
    from backend.config import Settings  # noqa: PLC0415

    settings = Settings()
    first = str(settings.default_models).split(",")[0].strip()
    bench = str(getattr(settings, "bench_model", "") or "").strip() or first
    check(f"default_models is relay ({first})", not is_official(first))
    check(f"bench_model is relay ({bench})", not is_official(bench))

    print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
    for fail in FAILS:
        print("  FAIL:", fail)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
