#!/usr/bin/env python3
"""同源轻量爬取：发现页面、表单、URL 参数与 JS 中出现的接口。"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from fingerprint import PageParser, SSL_CTX, UA, fetch

MAX_PAGES = 40
MAX_DEPTH = 2
INTERESTING = re.compile(r"(api|login|auth|upload|file|download|admin|user|account|"
                         r"search|query|report|export|import|webhook|callback|proxy|"
                         r"template|render|mail|message|chat)", re.I)


def same_origin(base, url):
    a, b = urlsplit(base), urlsplit(url)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def extract_js_endpoints(text):
    found = set()
    for match in re.findall(r"""["'`](/[A-Za-z0-9_./?=&%:-]{2,})["'`]""", text):
        found.add(match)
    for match in re.findall(r"""(?:fetch|axios\.(?:get|post)|open)\s*\(\s*["'`]([^"'`]+)""", text):
        found.add(match)
    return sorted(found)[:100]


def crawl(base):
    seen = set()
    queue = deque([(base.rstrip("/") + "/", 0)])
    pages = []
    js_endpoints = set()
    params = []

    while queue and len(pages) < MAX_PAGES:
        url, depth = queue.popleft()
        if url in seen:
            continue
        seen.add(url)
        status, headers, body = fetch(url)
        if status is None:
            continue
        ctype = headers.get("Content-Type", "")
        if "html" not in ctype and "javascript" not in ctype and status >= 400:
            continue
        text = body.decode("utf-8", "replace")
        if "javascript" in ctype or url.endswith(".js"):
            js_endpoints.update(extract_js_endpoints(text))
            continue

        parser = PageParser()
        try:
            parser.feed(text)
        except Exception:  # noqa: BLE001
            pass
        page = {"url": url, "status": status, "title": parser.title[:150],
                "forms": parser.forms[:20], "links": []}
        for link in parser.links:
            absolute = urljoin(url, link)
            if same_origin(base, absolute) and absolute not in seen:
                page["links"].append(absolute)
                if depth < MAX_DEPTH:
                    queue.append((absolute, depth + 1))
        for src in parser.scripts:
            absolute = urljoin(url, src)
            if same_origin(base, absolute) and absolute not in seen:
                queue.append((absolute, depth + 1))

        for key, values in parse_qs(urlsplit(url).query).items():
            params.append({"url": url, "name": key, "method": "GET",
                           "sample": values[0] if values else ""})
        for form in parser.forms:
            action = urljoin(url, form.get("action") or url)
            for field in form.get("inputs", []):
                if not field.get("name"):
                    continue
                params.append({"url": action, "name": field["name"],
                               "method": (form.get("method") or "get").upper(),
                               "type": field.get("type", ""), "sample": field.get("value", "")})
        pages.append(page)

    for item in list(params):
        match = re.search(r"[?&]([A-Za-z0-9_\[\]]+)=([^&\s]*)", item["url"])
        if match and match.group(1) != item["name"]:
            params.append({"url": item["url"], "name": match.group(1), "method": "GET",
                           "sample": match.group(2)})

    unique = {}
    for item in params:
        unique[(item["method"], item["url"], item["name"])] = item
    return {"base": base, "pages": pages,
            "js_endpoints": sorted(js_endpoints),
            "params": list(unique.values()),
            "upload_forms": [{"url": p["url"], "form": f} for p in pages for f in p["forms"]
                             if any(i.get("type") == "file" for i in f.get("inputs", []))]}


def main() -> int:
    global MAX_PAGES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", default=os.environ.get("TARGET_ENDPOINT", ""))
    parser.add_argument("--input", default="", help="targets.json 路径；默认 OUTPUT_DIR/targets.json")
    parser.add_argument("--out", default="")
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES)
    args = parser.parse_args()

    MAX_PAGES = args.max_pages

    out_dir = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))
    targets = []
    if args.targets.strip():
        targets = [line.strip() for line in args.targets.splitlines() if line.strip()]
    else:
        path = Path(args.input) if args.input else out_dir / "targets.json"
        if not path.exists():
            print(f"缺少 {path}，先运行 fingerprint.py 或传 --targets", file=sys.stderr)
            return 2
        targets = [item["url"] for item in json.loads(path.read_text(encoding="utf-8"))["targets"]]

    results = []
    for index, base in enumerate(targets, 1):
        slot = f"{index:02d}"
        surface = crawl(base)
        surface["slot"] = slot
        results.append(surface)
        print(f"[{slot}] {base}: pages={len(surface['pages'])} "
              f"params={len(surface['params'])} js={len(surface['js_endpoints'])} "
              f"uploads={len(surface['upload_forms'])}", file=sys.stderr)

    out_path = Path(args.out) if args.out else out_dir / "surface.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"count": len(results), "targets": results},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"path": str(out_path), "count": len(results)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
