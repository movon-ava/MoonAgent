"""Offline vulnerability intel: keyword search over the bundled POC index.

The index (``knowledge/pocs/index.jsonl``, built by ``scripts/import_pocs.py``)
holds ~1.7k records distilled from two Chinese POC collections:

* ``awesome-poc`` — 1000+ writeups, each with an impact block and a payload;
* ``peiqi`` — the PeiQi wiki, which additionally records the FOFA-style
  fingerprint (``网络测绘``) for every product.

What the solver needs is not prose: once it has fingerprinted a product it wants
"is there a known CVE / endpoint / payload for this exact version".  So each
record keeps title, product, affected versions, CVE ids, fingerprint, a one-line
summary and up to two payload snippets — and nothing else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

INDEX_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "pocs" / "index.jsonl"

MAX_RESULTS = 6
RENDER_CHARS = 3800
_SNIPPET_CHARS = 320
_TOKEN_RE = re.compile(r"[a-z0-9_.\-]{2,}|[\u4e00-\u9fff]{2,}")
_CVE_RE = re.compile(r"cve-\d{4}-\d{4,}", re.I)
_STOP = {
    "the", "and", "for", "with", "from", "this", "that", "you", "your", "http",
    "https", "www", "com", "get", "post", "vuln", "漏洞", "利用", "版本", "产品",
}


@dataclass
class Doc:
    id: str
    title: str
    product: str
    version: str
    cve: list[str] = field(default_factory=list)
    category: str = ""
    source: str = ""
    path: str = ""
    summary: str = ""
    fingerprint: str = ""
    snippets: list[str] = field(default_factory=list)


_cache: list[Doc] | None = None


def _tokens(text: str) -> list[str]:
    return [t for t in (m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")) if t not in _STOP]


def load(path: Path | str | None = None) -> list[Doc]:
    """Load (and memoise) the index; an empty list when it is missing."""
    global _cache
    if path is None and _cache is not None:
        return _cache
    target = Path(path) if path else INDEX_PATH
    docs: list[Doc] = []
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            docs.append(
                Doc(
                    id=raw.get("id", ""),
                    title=raw.get("title", ""),
                    product=raw.get("product", ""),
                    version=raw.get("version", ""),
                    cve=[c.upper() for c in raw.get("cve") or []],
                    category=raw.get("category", ""),
                    source=raw.get("source", ""),
                    path=raw.get("path", ""),
                    summary=raw.get("summary", ""),
                    fingerprint=raw.get("fingerprint", ""),
                    snippets=list(raw.get("snippets") or []),
                )
            )
    if path is None:
        _cache = docs
    return docs


def score(doc: Doc, needles: list[str], cves: list[str]) -> float:
    if not needles and not cves:
        return 0.0
    title = doc.title.lower()
    product = doc.product.lower()
    fingerprint = doc.fingerprint.lower()
    body = f"{doc.summary} {doc.version} {' '.join(doc.snippets)}".lower()
    total = 0.0
    if cves and any(c in doc.cve for c in cves):
        total += 8.0
    for needle in needles:
        if needle in product:
            total += 6.0
        if needle in title:
            total += 3.0
        if needle in fingerprint:
            total += 2.0
        if needle in body:
            total += 1.0
    return total


def _dedupe_key(doc: Doc) -> tuple[str, str]:
    title = re.sub(r"[\s\-_]+", "", doc.title.lower())
    return (title, ",".join(doc.cve))


def _richer(a: Doc, b: Doc) -> Doc:
    def value(doc: Doc) -> int:
        return (1 if doc.fingerprint else 0) * 2 + len(doc.snippets) + (1 if doc.summary else 0)

    return a if value(a) >= value(b) else b


def search(query: str, *, limit: int = MAX_RESULTS, docs: list[Doc] | None = None) -> list[Doc]:
    """Rank records against a free-form query (product, version, CVE, banner)."""
    pool = docs if docs is not None else load()
    needles = _tokens(query)
    cves = [c.lower() for c in _CVE_RE.findall(query)]
    if not needles and not cves:
        return []
    ranked: list[tuple[float, Doc]] = []
    for doc in pool:
        value = score(doc, needles, cves)
        if value > 0:
            ranked.append((value, doc))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].title))
    # The two collections overlap: keep the record that carries the fingerprint.
    merged: dict[tuple[str, str], Doc] = {}
    for _, doc in ranked:
        key = _dedupe_key(doc)
        merged[key] = _richer(merged[key], doc) if key in merged else doc
    return list(merged.values())[: max(1, limit)]


def _tidy(text: str, limit: int) -> str:
    """Drop fenced-code noise and reference links; keep one short line."""
    if not text:
        return ""
    text = text.replace("```", " ")
    for marker in ("参考链接", "参考：", "原文链接"):
        cut = text.find(marker)
        if cut > 0:
            text = text[:cut]
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].strip()


def render(docs: list[Doc], *, max_chars: int = RENDER_CHARS) -> str:
    if not docs:
        return ""
    blocks: list[str] = []
    for doc in docs:
        head = f"### {doc.title}"
        meta = [doc.category or doc.source]
        if doc.cve:
            meta.append(" / ".join(doc.cve))
        lines = [head, f"({', '.join(m for m in meta if m)})"]
        product = _tidy(doc.product, 60)
        version = _tidy(doc.version, 80)
        if product or version:
            lines.append(f"产品: {product or '?'}  影响版本: {version or '未标注'}")
        fingerprint = _tidy(doc.fingerprint, 160)
        if fingerprint:
            lines.append(f"指纹: {fingerprint}")
        summary = _tidy(doc.summary, 200)
        if summary:
            lines.append(f"简述: {summary}")
        for snippet in doc.snippets[:2]:
            lines.append("POC:\n" + snippet[:_SNIPPET_CHARS].replace("```", "").strip())
        if doc.source == "peiqi" and doc.path:
            lines.append(f"来源页: {doc.path}")
        blocks.append("\n".join(lines))
    out: list[str] = []
    used = 0
    for block in blocks:
        if used + len(block) > max_chars and out:
            break
        out.append(block)
        used += len(block) + 2
    return "\n\n".join(out)


def search_text(query: str, *, limit: int = MAX_RESULTS) -> str:
    """Convenience wrapper used by the ``search_pocs`` tool."""
    docs = load()
    if not docs:
        return "POC 索引为空（未导入离线库）。先按常规指纹识别，不要依赖这个工具。"
    hits = search(query, limit=limit, docs=docs)
    if not hits:
        return (
            f"没有匹配 “{query}” 的已知 POC。说明大概率是自定义/魔改版本，"
            "按常规黑盒流程做：指纹 → 已知端点 → 自构造 payload。"
        )
    return render(hits)


def brief_index() -> str:
    """One-line description of the corpus, for prompts and `--stats`."""
    docs = load()
    if not docs:
        return ""
    cves = sum(1 for d in docs if d.cve)
    return f"{len(docs)} 条 POC（{cves} 条带 CVE）"
