"""Import offline POC collections into a searchable index for the solver.

    .\\.venv\\Scripts\\python.exe scripts\\import_pocs.py --src "G:\\渗透测试\\Awesome-POC-2.0\\Awesome-POC-2.0" --source awesome-poc
    .\\.venv\\Scripts\\python.exe scripts\\import_pocs.py --src "G:\\渗透测试\\an_wang_bei_zi_liao\\PeiQiWiki\\docs\\wiki" --source peiqi
    .\\.venv\\Scripts\\python.exe scripts\\import_pocs.py --stats

Both collections share the same skeleton::

    # <product> <version> <vulnerability> [CVE-xxxx-xxxx]

    ## 漏洞描述 ... ## 漏洞影响 ... ## 网络测绘 ... ## 漏洞复现 (code fences)

so one extractor feeds both.  Only text lands in ``knowledge/pocs`` (images and
the original 800 MB of screenshots stay where they are); each record keeps the
detect fingerprints and the first two payload snippets, which is what the
solver actually needs when it has just fingerprinted a product.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "knowledge" / "pocs"
INDEX = OUT_DIR / "index.jsonl"

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,}", re.I)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
TAG_RE = re.compile(r"</?a-[^>]*>|</?[a-z-]+-[a-z-]*[^>]*>")
SECTION_RE = re.compile(r"^#{2,3}\s*(.+?)\s*$", re.M)
FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

SUMMARY_CHARS = 240
SNIPPET_CHARS = 400
MAX_SNIPPETS = 2
FINGERPRINT_CHARS = 300


def slugify(text: str) -> str:
    text = text.strip().lower()
    text = CVE_RE.sub(lambda m: m.group(0).lower(), text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "-", text)
    return text.strip("-")[:90] or "poc"


def sections_of(text: str) -> dict[str, str]:
    """Split markdown into ``{section title: body}`` chunks."""
    out: dict[str, str] = {}
    matches = list(SECTION_RE.finditer(text))
    for i, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.setdefault(title, text[start:end].strip())
    return out


def clean(text: str) -> str:
    text = IMAGE_RE.sub("", text)
    text = TAG_RE.sub("", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _section(parts: dict[str, str], *names: str) -> str:
    for name, body in parts.items():
        for want in names:
            if want in name:
                return body
    return ""


def _product(title: str, path: Path, source: str) -> str:
    if source == "peiqi":
        # docs/wiki/<category>/<Product>/<page>.md
        parents = path.parent.parts
        if len(parents) >= 2:
            return parents[-1]
    head = re.split(r"[\s，,：:（(]", title.strip(), maxsplit=1)[0]
    return head[:40] or "unknown"


def parse_file(path: Path, source: str) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    title_match = re.search(r"^#\s+(.+)$", raw, re.M)
    if not title_match:
        return None
    title = title_match.group(1).strip()
    body = raw[title_match.end():]
    parts = sections_of(body)
    desc = clean(_section(parts, "漏洞描述", "简介", "描述"))[:SUMMARY_CHARS]
    affected = clean(_section(parts, "漏洞影响", "影响版本", "影响范围"))[:200]
    fingerprint = clean(_section(parts, "网络测绘", "指纹", "测绘"))[:FINGERPRINT_CHARS]
    exploit = _section(parts, "漏洞复现", "复现", "利用")
    snippets = [s.strip()[:SNIPPET_CHARS] for s in FENCE_RE.findall(exploit) if s.strip()][:MAX_SNIPPETS]
    cves = sorted({c.upper() for c in CVE_RE.findall(f"{title}\n{desc}")})
    category = _peiqi_category(path) if source == "peiqi" else _category_from_path(path)

    record = {
        "id": slugify(title),
        "title": title[:160],
        "product": _product(title, path, source),
        "version": affected.replace("\n", " ")[:120],
        "cve": cves,
        "category": category,
        "source": source,
        "path": str(path),
        "summary": desc.replace("\n", " "),
        "fingerprint": fingerprint.replace("\n", " "),
        "snippets": snippets,
    }
    return record


PEIQI_CATEGORIES = {"cms", "frame", "iot", "language", "oa", "serverapp", "system", "webapp"}


def _peiqi_category(path: Path) -> str:
    """``...\\wiki\\<category>\\<Product>\\x.md`` -> ``<category>``."""
    parts = path.parts
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] == "wiki" and i + 1 < len(parts) - 1 and parts[i + 1] in PEIQI_CATEGORIES:
            return parts[i + 1]
    return path.parent.parent.name if len(path.parts) > 2 else path.parent.name


def _category_from_path(path: Path) -> str:
    """``...\\Awesome-POC-2.0\\<category>\\<maybe sub dirs>\\x.md`` -> ``<category>``."""
    parts = path.parts
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] == "Awesome-POC-2.0" and i + 1 < len(parts) - 1:
            return parts[i + 1]
    return path.parent.name


def iter_markdown(root: Path):
    for path in sorted(root.rglob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        yield path


def import_tree(root: Path, source: str) -> list[dict]:
    records: dict[str, dict] = {}
    if INDEX.exists():
        for line in INDEX.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                old = json.loads(line)
            except json.JSONDecodeError:
                continue
            records[old["id"]] = old
    added = 0
    for path in iter_markdown(root):
        record = parse_file(path, source)
        if not record:
            continue
        key = record["id"]
        if key in records and records[key]["source"] != source:
            key = f"{key}-{source}"
            record["id"] = key
        if key in records:
            continue
        records[key] = record
        added += 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with INDEX.open("w", encoding="utf-8", newline="\n") as fh:
        for record in sorted(records.values(), key=lambda r: r["id"]):
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{source}: +{added} 条，索引共 {len(records)} 条 -> {INDEX}")
    return list(records.values())


def stats() -> int:
    if not INDEX.exists():
        print("还没有索引，先跑 import。")
        return 1
    records = [json.loads(line) for line in INDEX.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_source: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for r in records:
        by_source[r["source"]] = by_source.get(r["source"], 0) + 1
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
    print(f"共 {len(records)} 条")
    print("来源:", ", ".join(f"{k}={v}" for k, v in sorted(by_source.items())))
    top = sorted(by_category.items(), key=lambda kv: -kv[1])[:12]
    print("分类:", ", ".join(f"{k}={v}" for k, v in top))
    print("带 POC 片段:", sum(1 for r in records if r["snippets"]))
    print("带指纹:", sum(1 for r in records if r["fingerprint"]))
    print("带 CVE:", sum(1 for r in records if r["cve"]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="导入离线 POC 库")
    parser.add_argument("--src", help="收藏目录（含 .md）")
    parser.add_argument("--source", default="awesome-poc", help="来源标记，如 awesome-poc / peiqi")
    parser.add_argument("--stats", action="store_true", help="只打印索引统计")
    args = parser.parse_args()
    if args.stats:
        return stats()
    if not args.src:
        parser.error("需要 --src 或 --stats")
    root = Path(args.src)
    if not root.is_dir():
        print(f"目录不存在: {root}", file=sys.stderr)
        return 2
    import_tree(root, args.source)
    return stats()


if __name__ == "__main__":
    raise SystemExit(main())
