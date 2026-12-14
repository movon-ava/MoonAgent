"""Capture the TSecBench leaderboard by driving a real browser.

The page is a SPA and the ranking comes from an API we could not guess, so we
listen to the browser's own network traffic instead: any JSON response whose
body mentions "leaderboard"/"entries"/model names is a candidate, and whatever
the page renders is dumped as a fallback.

Usage:
    python scripts/tsb_leaderboard.py --out logs/tsec-leaderboard.json [--headful]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - optional dependency
    print("playwright is not installed: pip install playwright", file=sys.stderr)
    raise SystemExit(2)

URL = "https://tsecbench.zc.tencent.com/#/leaderboard"
HITS: list[dict] = []


def interesting(url: str, body: str) -> bool:
    text = (url or "").lower()
    if any(word in text for word in ("leaderboard", "rank", "agent", "score")):
        return True
    snippet = body[:2000]
    return any(word in snippet for word in ("entries", "leaderboard", "total_score", "agent_name"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="logs/tsec-leaderboard.json")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--pages", type=int, default=6)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=not args.headful)
        page = browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0")

        def on_response(response) -> None:
            try:
                ctype = response.headers.get("content-type", "")
                if "json" not in ctype:
                    return
                body = response.text()
                if not interesting(response.url, body):
                    return
                try:
                    data = json.loads(body)
                except json.JSONDecodeError:
                    return
                HITS.append({"url": response.url, "data": data})
                print(f"[hit] {response.url} ({len(body)} bytes)")
            except Exception:  # noqa: BLE001 - response may be gone
                return

        page.on("response", on_response)
        page.goto(URL, wait_until="networkidle", timeout=90000)
        time.sleep(3)
        for index in range(1, args.pages):
            try:
                page.get_by_role("button", name=re.compile("下一页|next", re.I)).click(timeout=3000)
                time.sleep(2)
            except Exception:  # noqa: BLE001 - last page
                break

        cards = page.eval_on_selector_all(
            ".leaderboard-card, .agent-card, [class*=leaderboard] [class*=card]",
            "els => els.map(e => e.innerText)",
        )
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"hits": HITS, "cards": cards}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"cards={len(cards)} hits={len(HITS)} -> {out}")
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
