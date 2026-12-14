"""Record every JSON response the leaderboard page makes.

The public page shows an agent directory (118 cards) rather than a score table,
and the endpoint behind it is not obvious from the bundle, so we let a real
browser tell us: load the page, page through it, and dump every JSON response
to logs/tsb-net/ with a manifest.  Read the manifest, then fetch the payloads
directly with curl.

Usage:
    python scripts/tsb_net.py [--headful] [--pages 6] [--out logs/tsb-net]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://tsecbench.zc.tencent.com/#/leaderboard"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="logs/tsb-net")
    parser.add_argument("--pages", type=int, default=6)
    parser.add_argument("--headful", action="store_true")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    manifest: list[dict] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=not args.headful)
        page = browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0")

        def on_response(response) -> None:
            try:
                if "json" not in response.headers.get("content-type", ""):
                    return
                body = response.text()
            except Exception:  # noqa: BLE001 - response body may be gone
                return
            index = len(manifest)
            name = f"{index:03d}.json"
            (out / name).write_text(body, encoding="utf-8")
            manifest.append(
                {"index": index, "url": response.url, "file": name, "bytes": len(body), "status": response.status},
            )

        page.on("response", on_response)
        page.goto(URL, wait_until="networkidle", timeout=90000)
        time.sleep(2)
        for _ in range(args.pages - 1):
            try:
                page.get_by_role("button", name="下一页").click(timeout=3000)
            except Exception:  # noqa: BLE001 - last page or different control
                try:
                    page.get_by_text("下一页").click(timeout=3000)
                except Exception:  # noqa: BLE001 - give up paging
                    break
            time.sleep(2)

        cards = page.eval_on_selector_all("[class*=card]", "els => els.map(e => e.innerText).filter(t => t.trim())")
        (out / "cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
        browser.close()

    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"captured {len(manifest)} json responses, {len(cards)} cards -> {out}")
    for item in manifest:
        print(f"{item['index']:03d} {item['status']} {item['bytes']:>7} {item['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
