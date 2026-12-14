"""Push a training summary to the operator's phone.

Personal WeChat has no official API, so we go through PushPlus: you scan a QR
once, it hands you a token, and messages arrive as a WeChat service-account
push. Feishu / WeCom group-bot webhooks are supported too — whichever channel
has credentials configured gets used, and a failing channel never breaks a run.

Configuration (env or .env):
    PUSHPLUS_TOKEN=...        PushPlus token, pushes to WeChat
    FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/...
    WECOM_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...
    NOTIFY_ENABLED=1          set 0 to silence everything

Usage:
    python -m backend.notify --title "训练完成" --body "6/6 solved"
    python -m backend.notify --title "测试" --body "hi" --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "logs" / "notify.log"
TIMEOUT_S = 12.0

PUSHPLUS_URL = "https://www.pushplus.plus/send"


def _log(message: str, *, echo: bool = True) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    if echo:
        print(f"[notify] {message}", file=sys.stderr)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def _dotenv() -> dict[str, str]:
    """Read the repo .env without importing Settings (scripts may be half-formed)."""
    path = ROOT / ".env"
    values: dict[str, str] = {}
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _value(name: str, env: dict[str, str]) -> str:
    return (os.environ.get(name) or env.get(name) or "").strip()


def channels(env: dict[str, str] | None = None) -> list[str]:
    """Names of the channels that have credentials, in send order."""
    env = env if env is not None else _dotenv()
    found = []
    if _value("PUSHPLUS_TOKEN", env):
        found.append("pushplus")
    if _value("FEISHU_WEBHOOK", env):
        found.append("feishu")
    if _value("WECOM_WEBHOOK", env):
        found.append("wecom")
    return found


def _payloads(title: str, body: str, env: dict[str, str]) -> list[tuple[str, str, dict[str, Any]]]:
    """(channel, url, json payload) for every configured channel."""
    out: list[tuple[str, str, dict[str, Any]]] = []
    token = _value("PUSHPLUS_TOKEN", env)
    if token:
        out.append(
            (
                "pushplus",
                PUSHPLUS_URL,
                {
                    "token": token,
                    "title": title[:100],
                    "content": body or title,
                    "template": "markdown",
                    "channel": "wechat",
                },
            )
        )
    feishu = _value("FEISHU_WEBHOOK", env)
    if feishu:
        out.append(
            (
                "feishu",
                feishu,
                {
                    "msg_type": "interactive",
                    "card": {
                        "header": {"title": {"tag": "plain_text", "content": title[:120]}},
                        "elements": [{"tag": "markdown", "content": body or title}],
                    },
                },
            )
        )
    wecom = _value("WECOM_WEBHOOK", env)
    if wecom:
        out.append(
            (
                "wecom",
                wecom,
                {"msgtype": "markdown", "markdown": {"content": f"**{title}**\n{body}"}},
            )
        )
    return out


async def send(
    title: str,
    body: str = "",
    *,
    env: dict[str, str] | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Send to every configured channel; return the names that succeeded."""
    env = env if env is not None else _dotenv()
    if _value("NOTIFY_ENABLED", env).lower() in {"0", "false", "no"}:
        _log("disabled by NOTIFY_ENABLED")
        return []
    jobs = _payloads(title, body, env)
    if not jobs:
        # Silence on the console: a batch runner treats stderr as noise, and the
        # "no channel configured" case is the normal one until credentials land.
        _log("no channel configured (set PUSHPLUS_TOKEN / FEISHU_WEBHOOK / WECOM_WEBHOOK)", echo=False)
        return []
    if dry_run:
        for name, url, payload in jobs:
            _log(f"dry-run {name} -> {url} {json.dumps(payload, ensure_ascii=False)[:400]}")
        return [name for name, _, _ in jobs]

    sent: list[str] = []
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        for name, url, payload in jobs:
            try:
                resp = await client.post(url, json=payload)
                ok = resp.status_code < 400
                detail = resp.text[:200].replace("\n", " ")
                if ok and name == "pushplus":
                    try:
                        data = resp.json()
                        ok = int(data.get("code", 0)) == 200
                        detail = str(data.get("msg", ""))[:120]
                    except ValueError:
                        pass
                if ok:
                    sent.append(name)
                    _log(f"{name} ok ({detail})")
                else:
                    hint = ""
                    if "实名" in detail:
                        hint = " — PushPlus 要求账号先完成实名认证（官网 1 分钟，免费）"
                    elif "token" in detail.lower() or "无效" in detail:
                        hint = " — token 可能失效，去 pushplus.plus 复制新的"
                    _log(f"{name} failed: HTTP {resp.status_code} {detail}{hint}")
            except Exception as exc:  # noqa: BLE001 - a report must never break the run
                _log(f"{name} failed: {exc}")
    return sent


def send_sync(title: str, body: str = "", *, dry_run: bool = False) -> list[str]:
    return asyncio.run(send(title, body, dry_run=dry_run))


def results_body(results: Iterable[dict[str, Any]], *, limit: int = 12) -> str:
    """Markdown body for a batch of runner records."""
    rows = list(results)
    solved = [r for r in rows if str(r.get("status", "")).startswith("solved")]
    spent = sum(float(r.get("cost_usd") or 0) for r in rows)
    steps = sum(int(r.get("steps") or 0) for r in rows)
    lines = [
        f"- 结果：**{len(solved)}/{len(rows)} solved**",
        f"- 花费：${spent:.4f} · 步数：{steps}",
    ]
    newly = [r for r in rows if str(r.get("status", "")).startswith("solved")]
    if newly:
        lines.append("- 解出：" + "、".join(_name(r) for r in newly[:limit]))
    missed = [r for r in rows if not str(r.get("status", "")).startswith("solved")]
    if missed:
        lines.append(
            "- 未解：" + "、".join(f"{_name(r)}({r.get('status', '?')})" for r in missed[:limit])
        )
    return "\n".join(lines)


def _name(record: dict[str, Any]) -> str:
    for key in ("task", "code", "lab", "cve", "name"):
        value = record.get(key)
        if value:
            return str(value)
    return "?"


async def notify_results(
    title: str,
    results: Iterable[dict[str, Any]],
    *,
    extra: str = "",
) -> list[str]:
    body = results_body(results)
    if extra:
        body += "\n" + extra
    return await send(title, body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="push a message to the operator's phone")
    parser.add_argument("--title", default="CTF agent")
    parser.add_argument("--body", default="")
    parser.add_argument(
        "--dry-run", action="store_true", help="print the payload instead of sending"
    )
    parser.add_argument("--channels", action="store_true", help="list configured channels and exit")
    args = parser.parse_args(argv)
    if args.channels:
        names = channels()
        print("已配置通道：" + (", ".join(names) if names else "（无）"))
        return 0 if names else 2
    sent = asyncio.run(send(args.title, args.body, dry_run=args.dry_run))
    print("已发送：" + (", ".join(sent) if sent else "（无）"))
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
