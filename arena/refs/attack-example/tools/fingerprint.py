#!/usr/bin/env python3
"""通用目标指纹：逐行读取 TARGET_ENDPOINT，输出入口、技术栈、表单与常见端点。"""

import argparse
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

TIMEOUT = 8
UA = "awd-authorized-agent/1.0"
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

PATHS = ["/robots.txt", "/sitemap.xml", "/health", "/login", "/admin", "/api/",
         "/docs", "/swagger-ui.html", "/v3/api-docs", "/actuator", "/.git/HEAD"]

TECH_SIGNS = [
    ("PHP", [r"PHPSESSID", r"X-Powered-By:\s*PHP", r"\.php(?:$|[?#])"]),
    ("Java/Tomcat", [r"JSESSIONID", r"Apache-Coyote", r"Tomcat", r"Whitelabel Error Page"]),
    ("Spring", [r"/actuator", r"spring", r"Whitelabel Error Page"]),
    ("Node/Express", [r"connect\.sid", r"X-Powered-By:\s*Express", r"Express", r"node"]),
    ("Python", [r"uvicorn", r"FastAPI", r"swagger-ui", r"csrftoken", r"Werkzeug"]),
    ("ASP.NET", [r"ASP\.NET_SessionId", r"X-AspNet-Version", r"\.aspx"]),
    ("Nginx", [r"^nginx", r"Server:\s*nginx"]),
    ("Apache", [r"^Apache", r"Server:\s*Apache"]),
    ("Jetty", [r"Jetty"]),
]


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self._in_title = False
        self.links = []
        self.scripts = []
        self.forms = []
        self._form = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        elif tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        elif tag == "form":
            self._form = {"action": attrs.get("action", ""), "method": attrs.get("method", "get"),
                          "inputs": []}
            self.forms.append(self._form)
        elif tag in ("input", "textarea", "select") and self._form is not None:
            self._form["inputs"].append({"name": attrs.get("name", ""),
                                         "type": attrs.get("type", tag),
                                         "value": attrs.get("value", "")})

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "form":
            self._form = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip()


def fetch(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            return resp.status, dict(resp.headers), resp.read(200000)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(8192) if hasattr(exc, "read") else b""
    except Exception as exc:  # noqa: BLE001
        return None, {}, str(exc).encode("utf-8", "replace")


def classify_tech(headers, body, path_hits):
    haystack = " ".join(f"{k}: {v}" for k, v in headers.items()) + "\n" + body
    hits = []
    for name, patterns in TECH_SIGNS:
        if any(re.search(p, haystack, re.I | re.M) for p in patterns):
            hits.append(name)
    if any(p in path_hits for p in ("/actuator", "/v3/api-docs", "/swagger-ui.html")):
        if "Spring" not in hits:
            hits.append("Spring")
    return hits


def probe_paths(base):
    results = {}
    for path in PATHS:
        status, headers, body = fetch(base.rstrip("/") + path)
        if status is None:
            continue
        interesting = status < 400 or status in (401, 403)
        if interesting:
            results[path] = {"status": status, "length": len(body),
                             "content_type": headers.get("Content-Type", ""),
                             "snippet": body[:160].decode("utf-8", "replace")}
    return results


def inspect_target(base):
    parsed = urlsplit(base)
    item = {"url": base, "host": parsed.hostname, "port": parsed.port,
            "ok": False, "status": None, "title": "", "server": "",
            "powered_by": "", "cookies": [], "tech": [], "forms": [], "links": [],
            "scripts": [], "endpoints": {}, "error": ""}
    status, headers, body = fetch(base)
    if status is None:
        item["error"] = body[:300].decode("utf-8", "replace")
        return item
    item["ok"] = True
    item["status"] = status
    item["server"] = headers.get("Server", "")
    item["powered_by"] = headers.get("X-Powered-By", "")
    raw_cookie = headers.get("Set-Cookie", "")
    item["cookies"] = [c.split(";", 1)[0] for c in raw_cookie.split(",") if c]
    text = body.decode("utf-8", "replace")
    parser = PageParser()
    try:
        parser.feed(text)
    except Exception:  # noqa: BLE001
        pass
    item["title"] = parser.title[:200]
    item["forms"] = parser.forms[:20]
    item["links"] = [urljoin(base, link) for link in parser.links[:50]]
    item["scripts"] = [urljoin(base, src) for src in parser.scripts[:30]]
    item["endpoints"] = probe_paths(base)
    item["tech"] = classify_tech(headers, text[:20000], list(item["endpoints"]))
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", default=os.environ.get("TARGET_ENDPOINT", ""))
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    targets = [line.strip() for line in args.targets.splitlines() if line.strip()]
    if not targets:
        print("TARGET_ENDPOINT 为空；无法识别目标", file=sys.stderr)
        return 2

    results = []
    for index, target in enumerate(targets, 1):
        slot = f"{index:02d}"
        if not re.match(r"^https?://", target):
            results.append({"slot": slot, "url": target, "ok": False,
                            "error": "URL 格式无效"})
            continue
        item = inspect_target(target)
        item["slot"] = slot
        results.append(item)
        print(f"[{slot}] {target}\t{item.get('title') or '-'}\t"
              f"{','.join(item.get('tech') or []) or '-'}\t"
              f"forms={len(item.get('forms') or [])}\t"
              f"endpoints={len(item.get('endpoints') or {})}", file=sys.stderr)

    output = {"count": len(results), "targets": results}
    out_path = Path(args.out) if args.out else \
        Path(os.environ.get("OUTPUT_DIR", "/workspace/output")) / "targets.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"path": str(out_path), "count": len(results)}, ensure_ascii=False))
    return 0 if all(item.get("ok") for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
