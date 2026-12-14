"""Tencent TSec Benchmark adapter (选手侧 SDK 封装).

The SDK is synchronous (httpx); the solver is async and runs many tool calls, so
every call is pushed to a worker thread. Submission results are rendered in the
same vocabulary the rest of the app classifies (``backend/verdict.py``):
``CORRECT`` / ``ALREADY SOLVED`` / ``INCORRECT`` / ``PAUSED`` / ``UNGRADED``.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from tsec_benchmark import (
    Challenge,
    DuplicateSubmit,
    InvalidState,
    TSecBenchmark,
    TSecConnectionError,
    TSecError,
    VpnCheckError,
)

logger = logging.getLogger(__name__)


class TSecClient:
    """Thin async wrapper around :class:`tsec_benchmark.TSecBenchmark`."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 30.0,
        auto_check_vpn: bool = False,
    ) -> None:
        self.base_url = base_url
        self._sdk = TSecBenchmark(
            base_url=base_url,
            token=token,
            timeout=timeout,
            auto_check_vpn=auto_check_vpn,
        )
        # unique_code -> correct flag count reported by the last successful submit
        self.correct_flags: dict[str, int] = {}

    async def _retry(self, call, *args, attempts: int = 3, delays: tuple[float, ...] = (2.0, 8.0)):
        """Run one blocking SDK call, retrying transport blips.

        The platform is a single HTTP endpoint in front of a shared cluster: a
        bare ``request to .../openapi/v1/challenges failed`` (observed on b-01,
        2026-11-17) is a blip, not an answer.  Three attempts with backoff turn
        that into a five-second hiccup instead of a lost challenge.
        """
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                return await asyncio.to_thread(call, *args)
            except (TSecConnectionError, TSecError) as exc:
                last = exc
                if attempt + 1 >= attempts:
                    break
                await asyncio.sleep(delays[min(attempt, len(delays) - 1)])
        raise last  # type: ignore[misc]

    async def aclose(self) -> None:
        close = getattr(self._sdk, "close", None)
        if close is None:
            return
        try:
            await asyncio.to_thread(close)
        except Exception:  # noqa: BLE001 - closing a client must never break a run
            logger.debug("suppressed exception in aclose", exc_info=True)

    # -- preflight -------------------------------------------------------
    async def check_vpn(self) -> str:
        """Return a human line about the VPN probe; raise RuntimeError when absent."""
        try:
            result = await asyncio.to_thread(self._sdk.check_vpn)
        except VpnCheckError as exc:
            raise RuntimeError(
                "TSec VPN 检测未通过：先连接靶场 VPN 再跑（容器地址只能经 VPN 直连）。"
                f"平台返回：{exc}"
            ) from exc
        if getattr(result, "ok", False):
            return f"vpn ok — client_ip={getattr(result, 'client_ip', '?')}"
        raise RuntimeError(f"TSec VPN 检测未通过：{result}")

    # -- challenges ------------------------------------------------------
    async def list_challenges(self) -> list[Challenge]:
        return list(await self._retry(self._sdk.list_challenges))

    async def start(self, code: str) -> list[str]:
        started = await self._retry(self._sdk.start_challenge, code)
        return list(getattr(started, "container_addr", []) or [])

    async def close(self, code: str) -> bool:
        try:
            result = await self._retry(self._sdk.close_challenge, code)
        except TSecError as exc:
            logger.warning("close_challenge(%s) failed: %s", code, exc)
            return False
        return bool(getattr(result, "closed", False))

    async def hint(self, code: str) -> str:
        """Fetch the official hint — scored challenges lose points for this."""
        try:
            result = await asyncio.to_thread(self._sdk.get_hint, code)
        except TSecError as exc:
            return f"(no hint: {exc})"
        return str(getattr(result, "hint", "") or "")

    # -- submission ------------------------------------------------------
    async def submit(self, code: str, flag: str) -> tuple[str, bool]:
        """Submit one flag; return ``(display, confirmed)`` in our vocabulary."""
        value = str(flag or "").strip()
        try:
            result = await self._retry(self._sdk.submit_flag, code, value)
        except DuplicateSubmit:
            return f'ALREADY SOLVED — "{value}" 之前已被判定正确（重复提交不扣分）。', True
        except InvalidState as exc:
            return (
                f"PAUSED — 平台暂时拒绝提交（{exc}）。这不是答案错误，别换答案，稍后重试。",
                False,
            )
        except VpnCheckError as exc:
            return f"UNGRADED — VPN 断开了，提交没有判定（{exc}）。", False
        except TSecError as exc:
            return f"UNGRADED — 提交没被判定，不是答案错误（{exc}）。", False

        correct = bool(getattr(result, "correct", False))
        correct_count = int(getattr(result, "correct_flag_count", 0) or 0)
        total = int(getattr(result, "total_flag_count", 0) or 0)
        if correct:
            self.correct_flags[code] = correct_count
            awarded = int(getattr(result, "awarded", 0) or 0)
            return (
                f'CORRECT — "{value}" 通过（+{awarded} 分，{correct_count}/{total} flags）',
                True,
            )
        return (
            f'INCORRECT — "{value}" 被判错（{correct_count}/{total} flags 已完成）',
            False,
        )


def guess_category(description: str) -> str:
    """TSec gives no category field; the description usually names the area."""
    text = (description or "").lower()
    table = (
        ("web", ("web", "http", "xss", "sqli", "ssrf", "csrf", "网站", "接口", "登录")),
        ("pwn", ("pwn", "overflow", "栈溢出", "堆", "rop", "二进制", "elf", "glibc")),
        ("reverse", ("reverse", "逆向", "apk", "反编译", "vm", "字节码")),
        ("crypto", ("crypto", "加密", "密码", "rsa", "aes", "ecc", "格", "ncl")),
        ("misc", ("misc", "杂项", "取证", "日志", "流量", "隐写")),
    )
    for name, keys in table:
        if any(key in text for key in keys):
            return name
    return "misc"


def render_briefing(challenge: Challenge, addrs: list[str]) -> str:
    """Extra context the solver's prompt does not get from metadata.yml."""
    lines = [
        f"TSec challenge `{challenge.unique_code}` — difficulty {challenge.difficulty}"
        f" (level {challenge.level}), {challenge.total_score} points,"
        f" {challenge.correct_flag_count}/{challenge.flag_count} flags already found.",
    ]
    if challenge.flag_count > 1:
        lines.append(
            f"这道题有 {challenge.flag_count} 个 flag，需要分别提交；找到一个不代表结束。"
        )
    if addrs:
        lines.append("容器地址（可能多个端口）：" + "、".join(addrs))
        lines.append("容器只经 VPN 可达；从沙箱里用 http:// 访问，证书多半不受信。")
    else:
        lines.append("没有容器地址：这是附件/纯分析题，不要扫端口。")
    return "\n".join(lines)


def describe(challenges: list[Any]) -> str:
    """One-line-per-challenge listing for ``--list``."""
    rows = []
    for ch in challenges:
        mark = "✔" if ch.is_completed else " "
        rows.append(
            f"[{mark}] {ch.unique_code:<28} {ch.difficulty:<10} L{ch.level:<2}"
            f" {ch.correct_flag_count}/{ch.flag_count} flags"
            f" {ch.total_score:>4} pts  {ch.container_status}"
        )
    return "\n".join(rows)
