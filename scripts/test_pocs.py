"""Offline POC index: loading, ranking, dedupe and rendering."""

from __future__ import annotations

import sys

from backend import pocs

CHECKS = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        print(f"FAIL {name} {detail}")
        raise SystemExit(1)
    print(f"ok   {name}")


def main() -> int:
    docs = pocs.load()
    check("index loads", len(docs) > 1200, f"({len(docs)})")
    check(
        "records carry payloads",
        sum(1 for d in docs if d.snippets) > 1000,
        f"({sum(1 for d in docs if d.snippets)})",
    )
    check(
        "records carry fingerprints",
        sum(1 for d in docs if d.fingerprint) > 800,
        f"({sum(1 for d in docs if d.fingerprint)})",
    )

    hits = pocs.search("CVE-2025-3248", limit=3)
    check("exact CVE hits", bool(hits) and hits[0].cve, hits[0].title if hits else "none")
    check("CVE hit is ranked first", any("3248" in c for c in hits[0].cve))

    ofbiz = pocs.search("apache ofbiz 18.12", limit=4)
    check("product+version hits", len(ofbiz) >= 2, f"({len(ofbiz)})")
    check("product appears in title", all("ofbiz" in d.title.lower() for d in ofbiz))

    keys = [(d.title.lower(), tuple(d.cve)) for d in pocs.search("ofbiz", limit=6)]
    check("search dedupes duplicate titles", len(keys) == len(set(keys)), str(keys))

    rendered = pocs.render(ofbiz[:2])
    check("render has a heading", "###" in rendered)
    check("render keeps a payload", "POC:" in rendered or "产品:" in rendered)
    check("render is bounded", len(pocs.render(pocs.search("apache", limit=6))) <= pocs.RENDER_CHARS + 600)

    check("empty query yields nothing", pocs.search("   ") == [])
    text = pocs.search_text("zzzz-not-a-product-zzzz")
    check("miss is explained", "没有匹配" in text, text[:60])
    check("stats line is human readable", "条 POC" in pocs.brief_index())
    return 0


if __name__ == "__main__":
    sys.exit(main())
