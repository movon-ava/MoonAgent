"""List every request the leaderboard page issues, and what a card click triggers.

The page exposes an agent showcase whose backing call we cannot guess, so we log
the whole traffic (url + status + content-type) while loading, paging, and
clicking one card.  The log is plain text so it is cheap to grep.

Usage:
    python scripts/tsb_trace.py [--headful] [--log logs/tsb-trace.txt]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://tsecbench.zc.tencent.com/#/leaderboard"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="logs/tsb-trace.txt")
    parser.add_argument("--headful", action="store_true")
    args = parser.parse_args()
    lines: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome",
            headless=not args.headful,
            # WinINET here points at 127.0.0.1:7890; Chrome honours it even when a
            # context proxy is set, so disable proxying at the process level too.
            args=["--no-proxy-server", "--proxy-bypass-list=*"],
        )
        context = browser.new_context(
            proxy={"server": "direct://"},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0",
        )
        page = context.new_page()
        page.on(
            "response",
            lambda r: lines.append(f"{r.status:>3} {r.request.method:<4} {r.headers.get('content-type','')[:30]:<30} {r.url}"),
        )
        page.on("console", lambda m: lines.append(f"CONSOLE {m.type}: {m.text[:200]}"))
        page.goto(URL, wait_until="networkidle", timeout=90000)
        page.wait_for_timeout(4000)
        lines.append(f"--- title: {page.title()}")
        lines.append(f"--- body head: {page.inner_text('body')[:400]}")

        cards = page.locator("[class*=card]")
        lines.append(f"--- cards: {cards.count()}")
        if cards.count():
            try:
                cards.first.click(timeout=5000)
                page.wait_for_timeout(4000)
                lines.append(f"--- after click url: {page.url}")
                lines.append(f"--- after click body: {page.inner_text('body')[:600]}")
            except Exception as exc:  # noqa: BLE001 - click is best effort
                lines.append(f"--- click failed: {type(exc).__name__}: {exc}")
        browser.close()

    out = Path(args.log)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-40:]))
    print(f"\n{len(lines)} lines -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
