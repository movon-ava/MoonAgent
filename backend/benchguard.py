"""跑题/跑榜的模型闸门：官方 key 只允许用于 agent 自身优化，不允许用于评测跑批。

规则来源（用户 2026-11-17 明确要求）：
    「做题用的还是官 key 的 token，这是绝对不允许的」
    「题目测试用中转站的 key，优化 agent 用官 key」

用法（在每个 runner 选定模型之后调用一次）：

    from backend.benchguard import require_relay
    require_relay(args.model)

放行条件：
- 模型 spec 的 provider 不在 OFFICIAL_PROVIDERS 里（例如 agw/…、noxbin/…、cssm/…）；
- 或者显式设置 `CTF_ALLOW_OFFICIAL_RUNS=1`（只应在用户当面临时授权时使用）。
"""

from __future__ import annotations

import os

# 直连官方计费的 provider 名（backend/providers 里的 provider key）
OFFICIAL_PROVIDERS = {"deepseek", "openai", "anthropic", "gemini"}

ALLOW_ENV = "CTF_ALLOW_OFFICIAL_RUNS"


class BenchModelError(RuntimeError):
    """在跑批场景下使用了直连官方计费的模型。"""


def provider_of(spec: str) -> str:
    return (spec or "").split("/", 1)[0].strip().lower()


def is_official(spec: str) -> bool:
    return provider_of(spec) in OFFICIAL_PROVIDERS


def require_relay(spec: str, *, where: str = "这个 runner") -> str:
    """跑批前置检查：命中官方 provider 且未显式放行时直接终止（退出码 3）。

    返回原 spec，方便写成 `spec = require_relay(spec)`。
    """
    if not spec:
        return spec
    if not is_official(spec):
        return spec
    if os.environ.get(ALLOW_ENV) == "1":
        print(f"[benchguard] 警告：{where} 正在用官方计费模型 {spec}（{ALLOW_ENV}=1 已放行）")
        return spec
    raise SystemExit(
        f"[benchguard] 拒绝在跑批中使用官方计费模型 {spec}。\n"
        f"  跑题/跑榜请用中转：--model agw/deepseek-v4.1-flash 或 noxbin/deepseek-v4.1-flash\n"
        f"  （或在 .env 里把 BENCH_MODEL 设成中转 spec）\n"
        f"  确实需要官方 key 时（仅限 agent 自身优化），显式设 {ALLOW_ENV}=1。"
    )
