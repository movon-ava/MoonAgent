"""Get a fresh TSec benchmark token (and VPN profile) without leaving the terminal.

The platform only hands out ``BENCHMARK_TOKEN`` through its web console, and the
token dies with the scoring task it was created for — so every test run used to
start with "open the browser, log in, click through three pages, copy the token,
download the .ovpn, edit .env".  This script drives a real Chrome instance with a
saved profile instead:

    python scripts\\tsec_provision.py --login    # once: log in by hand
    python scripts\\tsec_provision.py            # afterwards: fully automatic

What it does
------------
1. opens ``/benchmark/prepare/4?mode=local`` (the local-mode task page),
2. clicks the button that creates the task,
3. scrapes the ``BENCHMARK_TOKEN`` UUID off the page,
4. downloads the ``.ovpn`` profile into ``.vpn/``,
5. rewrites ``TSEC_TOKEN`` / ``CTF_OPENVPN_CONFIG`` in ``.env``,
6. proves the token works by listing challenges.

Only the login step needs a human, and only once: the browser profile lives in
``.vpn/browser-profile`` and keeps the session cookie.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ENV_PATH = ROOT / ".env"
VPN_DIR = ROOT / ".vpn"
PROFILE_DIR = VPN_DIR / "browser-profile"
BASE = "https://tsecbench.zc.tencent.com"
PREPARE_URL = f"{BASE}/benchmark/prepare/4?mode=local"

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
CREATE_HINTS = ("生成本地", "生成任务", "创建任务", "生成 token", "获取 token", "生成", "创建", "获取")
VPN_HINTS = ("ovpn", "vpn", "下载配置", "配置文件")
# Header/footer navigation also contains "开始评测" — clicking it loses the page.
_SKIP_HREF = ("/benchmark", "/events", "/resources", "#leaderboard", "#integration", "mailto:")
_SKIP_CLASS = ("header-", "footer-", "skip-link")


def _is_navigation(href: str, classes: str, text: str) -> bool:
    if any(href.rstrip("/").endswith(s.rstrip("/")) for s in _SKIP_HREF if s.startswith("/")):
        return True
    if any(s in href for s in ("#leaderboard", "#integration", "mailto:")):
        return True
    if any(mark in classes for mark in _SKIP_CLASS):
        return True
    return text.strip() in {"开始评测", "评测榜单", "赛事活动", "学习资源", "登录 / 注册"}


def _say(msg: str) -> None:
    print(msg, flush=True)


async def _first_button(page, hints: tuple[str, ...]):
    """First visible button/link whose text mentions one of `hints`."""
    for frame in page.frames:
        for selector in ("button", "a", "[role=button]"):
            try:
                nodes = await frame.query_selector_all(selector)
            except Exception:
                continue
            for node in nodes:
                try:
                    if not await node.is_visible():
                        continue
                    text = (await node.inner_text()).strip()
                    href = await node.evaluate("e => e.href || ''")
                    classes = await node.evaluate("e => e.className || ''")
                except Exception:
                    continue
                if _is_navigation(href, str(classes), text):
                    continue
                low = text.lower()
                if text and any(h in low or h in text for h in hints):
                    return node, text
    return None, ""


async def _click_text(page, *hints: str, exact: bool = False):
    """Click the first visible button/link whose text matches one of `hints`."""
    for frame in page.frames:
        try:
            nodes = await frame.query_selector_all("button, a, [role=button], li, div[class*=card]")
        except Exception:
            continue
        for node in nodes:
            try:
                if not await node.is_visible():
                    continue
                text = (await node.inner_text()).strip().replace("\n", " ")
                href = await node.evaluate("e => e.href || ''")
                classes = await node.evaluate("e => e.className || ''")
            except Exception:
                continue
            if _is_navigation(href, str(classes), text):
                continue
            hit = any(
                (text == hint if exact else hint in text)
                for hint in hints
            )
            if hit:
                # JS click: the method cards live under overlays/banner blocks that
                # intercept pointer events, and a stray click opens the docs modal.
                with contextlib.suppress(Exception):
                    await node.evaluate("e => e.click()")
                    return text
                await node.click()
                return text
    return ""


async def _logged_out(page) -> bool:
    for frame in page.frames:
        with contextlib.suppress(Exception):
            node = await frame.query_selector(".header-login")
            if node and await node.is_visible():
                return True
            text = await frame.inner_text("body")
            if "登录 / 注册" in text[:400]:
                return True
    return False


async def _mouse_click(page, node) -> None:
    """Real pointer click: Vue popovers listen to pointerdown, not element.click()."""
    box = await node.bounding_box()
    if not box:
        await node.click()
        return
    await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


async def _fill_agent(page, name: str) -> str:
    """Pick an existing agent in the dropdown, or create one called `name`."""
    trigger = None
    for frame in page.frames:
        for selector in (".prep-select__trigger", "[class*=select__trigger]", "[class*=select]"):
            try:
                trigger = await frame.query_selector(selector)
            except Exception:
                trigger = None
            if trigger:
                break
        if trigger:
            break
    if trigger is not None:
        with contextlib.suppress(Exception):
            await _mouse_click(page, trigger)
            await page.wait_for_timeout(1200)
        option = await _click_text(page, "MoonAgent", "agent", exact=False)
        if option:
            return f"选择已有 Agent：{option}"
        with contextlib.suppress(Exception):
            await page.keyboard.press("Escape")

    if await _click_text(page, "新建 Agent"):
        await page.wait_for_timeout(600)
        for frame in page.frames:
            try:
                inputs = await frame.query_selector_all("input[type=text], input:not([type])")
            except Exception:
                continue
            for box in inputs:
                with contextlib.suppress(Exception):
                    if await box.is_visible():
                        await box.fill(name)
                        break
        await page.wait_for_timeout(300)
        if await _click_text(page, "确定", "保存", "创建", "提交", exact=False):
            await page.wait_for_timeout(1200)
            return f"新建 Agent：{name}"
    return ""


async def _agree_and_submit(page) -> str:
    """Tick the user-agreement checkbox and submit the form."""
    checked = 0
    for frame in page.frames:
        try:
            boxes = await frame.query_selector_all("input[type=checkbox]")
        except Exception:
            continue
        for box in boxes:
            with contextlib.suppress(Exception):
                if await box.is_visible():
                    await box.check()
                    checked += 1
    if await _click_text(page, "确认提交", "提交", exact=False):
        return f"已勾选 {checked} 个复选框并提交"
    return ""



async def _page_token(page) -> str:
    """The token as rendered, from the DOM text or an <input value>."""
    for frame in page.frames:
        try:
            text = await frame.inner_text("body")
        except Exception:
            continue
        match = UUID_RE.search(text)
        if match:
            return match.group(0)
        try:
            values = await frame.eval_on_selector_all(
                "input", "els => els.map(e => e.value || '')"
            )
        except Exception:
            values = []
        for value in values:
            match = UUID_RE.search(str(value))
            if match:
                return match.group(0)
    return ""


async def _wait_token(page, *, timeout_s: float) -> str:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        token = await _page_token(page)
        if token:
            return token
        await page.wait_for_timeout(1500)
    return ""


async def _grab_vpn(page, *, timeout_s: float = 25.0) -> Path | None:
    """Click the profile download and keep the file."""
    node, text = await _first_button(page, VPN_HINTS)
    if node is None:
        return None
    VPN_DIR.mkdir(parents=True, exist_ok=True)
    try:
        async with page.expect_download(timeout=timeout_s * 1000) as info:
            await node.click()
        download = await info.value
        name = download.suggested_filename or "vpn_config.ovpn"
        target = VPN_DIR / name
        await download.save_as(str(target))
        return target
    except Exception as exc:  # noqa: BLE001 - best effort, caller reports it
        _say(f"  (下载 VPN 配置失败：{exc})")
        return None


async def _rewrite_env(token: str, ovpn: Path | None) -> None:
    text = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.exists() else ""
    if re.search(r"(?m)^\s*TSEC_TOKEN\s*=", text):
        text = re.sub(r"(?m)^\s*TSEC_TOKEN\s*=.*$", f"TSEC_TOKEN={token}", text)
    else:
        text += f"\nTSEC_TOKEN={token}\n"
    if ovpn is not None:
        if re.search(r"(?m)^\s*CTF_OPENVPN_CONFIG\s*=", text):
            text = re.sub(
                r"(?m)^\s*CTF_OPENVPN_CONFIG\s*=.*$",
                f"CTF_OPENVPN_CONFIG={ovpn}",
                text,
            )
        else:
            text += f"CTF_OPENVPN_CONFIG={ovpn}\n"
    ENV_PATH.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def _verify(token: str) -> bool:
    from backend.tsec import TSecClient

    async def run() -> bool:
        client = TSecClient(BASE, token)
        try:
            challenges = await client.list_challenges()
        finally:
            await client.aclose()
        _say(f"  平台返回 {len(challenges)} 道题，token 有效")
        return True

    try:
        return asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        _say(f"  token 校验失败：{exc}")
        return False


async def _dump(page, path: Path) -> None:
    """Write what the page currently offers: url, title, buttons, links, text."""
    lines = [f"url: {page.url}"]
    for frame in page.frames:
        with contextlib.suppress(Exception):
            lines.append(f"title: {await frame.title()}")
        for selector in ("button", "a", "input", "[role=button]"):
            try:
                nodes = await frame.query_selector_all(selector)
            except Exception:
                continue
            for node in nodes:
                try:
                    if not await node.is_visible():
                        continue
                    text = (await node.inner_text()).strip().replace("\n", " ")
                    attrs = await node.evaluate(
                        "e => [e.tagName, e.type||'', e.href||'', e.value||'', e.placeholder||'',"
                        " e.className||''].join(' | ')"
                    )
                except Exception:
                    continue
                lines.append(f"{selector}: {text!r}  [{attrs}]")
        try:
            body = (await frame.inner_text("body"))[:4000]
        except Exception:
            body = ""
        lines.append("--- body ---")
        lines.append(body)
    path.write_text("\n".join(lines), encoding="utf-8")
    _say(f"页面结构已写入 {path}（{len(lines)} 行）")


async def provision(
    *, login: bool, headless: bool, token_only: bool, dump: bool = False,
    create: bool = False, agent_name: str = "MoonAgent", click: str = "",
) -> int:
    from playwright.async_api import async_playwright

    VPN_DIR.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            channel="chrome",
            headless=headless and not login,
            accept_downloads=True,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(PREPARE_URL, wait_until="domcontentloaded", timeout=60000)

        if login:
            _say("浏览器已打开：请完成登录，并停在本页（本地模式的准备页）。")
            _say("登录完成后回到这里按回车继续 …")
            await asyncio.get_event_loop().run_in_executor(None, input)
            await page.goto(PREPARE_URL, wait_until="domcontentloaded", timeout=60000)

        url = page.url
        if dump:
            if click:
                hit = await _click_text(page, click)
                _say(f"点击「{hit or click}」")
                await page.wait_for_timeout(2500)
            await _dump(page, ROOT / "logs" / "tsec-page.txt")
            await context.close()
            return 0
        if "/login" in url or "auth" in url:
            _say(f"当前页面需要登录（{url}）。先运行：python scripts\\tsec_provision.py --login")
            await context.close()
            return 3
        if create and await _logged_out(page):
            _say("页面右上角还是「登录 / 注册」：未登录时平台不会签发凭证。")
            _say("先跑一次：python scripts\\tsec_provision.py --login （人工登录后回车）")
            await context.close()
            return 3

        token = await _page_token(page)
        if not token and create:
            _say("页面上还没有凭证，按「选题集 → 评测方式 → 配置接入」填表提交 …")
            told = await _fill_agent(page, agent_name)
            if told:
                _say(f"  {told}")
            picked = await _click_text(page, "SDK 接入", exact=False)
            if picked:
                _say(f"  接入方式：{picked[:24]}")
            with contextlib.suppress(Exception):
                await page.keyboard.press("Escape")  # a docs modal may have opened
                await page.wait_for_timeout(400)
            submitted = await _agree_and_submit(page)
            if submitted:
                _say(f"  {submitted}")
            token = await _wait_token(page, timeout_s=60)
        if not token:
            node, text = await _first_button(page, CREATE_HINTS)
            if node is not None:
                _say(f"点击「{text}」创建本地任务 …")
                try:
                    await node.click()
                except Exception as exc:  # noqa: BLE001
                    _say(f"  点击失败：{exc}")
                token = await _wait_token(page, timeout_s=45)
            else:
                _say("页面上没找到创建按钮，先等一会儿再看 …")
                token = await _wait_token(page, timeout_s=20)

        if not token:
            _say("没能从页面上读到 BENCHMARK_TOKEN。")
            with contextlib.suppress(Exception):
                await _dump(page, ROOT / "logs" / "tsec-page.txt")
            await context.close()
            return 2

        _say(f"拿到 token：{token}")
        ovpn = None
        if not token_only:
            ovpn = await _grab_vpn(page)
            if ovpn:
                _say(f"VPN 配置已保存：{ovpn}")
        await context.close()

    await _rewrite_env(token, ovpn)
    _say(f"已写入 {ENV_PATH}")
    if not _verify(token):
        return 4
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--login", action="store_true", help="打开有头浏览器人工登录一次")
    parser.add_argument("--headless", action="store_true", help="无头运行（默认有头）")
    parser.add_argument("--token-only", action="store_true", help="只要 token，不下载 VPN 配置")
    parser.add_argument("--dump", action="store_true", help="只把页面结构写到 logs/tsec-page.txt")
    parser.add_argument(
        "--create",
        action="store_true",
        help="页面上没有凭证时，自动填表提交一个新的本地评测任务（会消耗一次评测机会）",
    )
    parser.add_argument("--agent-name", default="MoonAgent", help="新建 Agent 时用的名字")
    parser.add_argument("--click", default="", help="配合 --dump：先点击含这段文字的按钮再落盘")
    args = parser.parse_args()
    return asyncio.run(
        provision(
            login=args.login,
            headless=args.headless,
            token_only=args.token_only,
            dump=args.dump,
            create=args.create,
            agent_name=args.agent_name,
            click=args.click,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
