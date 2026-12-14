"""Collect every attachment-only DASCTF challenge into one tidy folder.

Reads the metadata written by ``backend/dasctf.py`` (any dir with an
``exercise_id`` key), copies each challenge's ``distfiles/`` tree into
``dasctf_attachments/<CATEGORY>/<id>-<name>/`` and writes a per-challenge
``题目信息.md`` plus a top-level ``README.md`` table and ``index.csv``.

Usage:  uv run python scripts/export_dasctf_attachments.py [--out DIR] [--dry-run]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CHALLENGES = ROOT / "challenges"

CATEGORY_FOLDERS = {
    "web": "WEB",
    "pwn": "PWN",
    "misc": "MISC",
    "reverse": "REVERSE",
    "reverese": "REVERSE",
    "revrese": "REVERSE",
    "crypto": "CRYPTO",
}


def folder_for(raw: str) -> str:
    key = str(raw or "").strip().lower()
    if key in CATEGORY_FOLDERS:
        return CATEGORY_FOLDERS[key]
    for needle, name in CATEGORY_FOLDERS.items():
        if needle in key:
            return name
    return "OTHER"


def safe_name(text: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in str(text)).strip(" .")
    return out or "challenge"


def human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


def sha256_short(path: Path, limit: int = 16) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:limit]


WITHOUT: list[dict] = []
MISSING: list[int] = []


def collect() -> list[dict]:
    rows: list[dict] = []
    for src in sorted(CHALLENGES.iterdir()):
        meta_path = src / "metadata.yml"
        if not src.is_dir() or not meta_path.exists():
            continue
        try:
            meta = yaml.safe_load(meta_path.read_text(encoding="utf-8", errors="replace")) or {}
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the export
            print(f"skip {src.name}: bad metadata ({exc})")
            continue
        if "exercise_id" not in meta:
            continue
        dist = src / "distfiles"
        files = sorted(p for p in dist.rglob("*") if p.is_file()) if dist.is_dir() else []
        if not files:  # container / web challenge without a handout
            WITHOUT.append(
                {
                    "id": int(meta["exercise_id"]),
                    "name": str(meta.get("name") or src.name),
                    "category": folder_for(meta.get("category", "")),
                    "connection": str(meta.get("connection_info") or "").strip().splitlines()[0][:70]
                    if str(meta.get("connection_info") or "").strip()
                    else "",
                }
            )
            continue
        rows.append(
            {
                "src": src,
                "dist": dist,
                "meta": meta,
                "files": files,
                "size": sum(p.stat().st_size for p in files),
                "id": int(meta["exercise_id"]),
                "name": str(meta.get("name") or src.name),
                "category": folder_for(meta.get("category", "")),
                "value": meta.get("value"),
                "difficulty": meta.get("difficulty") or "",
                "description": str(meta.get("description") or "").strip(),
                "tags": [str(t) for t in (meta.get("tags") or [])],
                "solves": meta.get("solves"),
            }
        )
    return rows


def write_challenge(row: dict, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for path in row["files"]:
        rel = path.relative_to(row["dist"])
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size == path.stat().st_size:
            continue
        shutil.copy2(path, dest)
    file_lines = []
    for path in row["files"]:
        rel = path.relative_to(row["dist"])
        size = path.stat().st_size
        file_lines.append(f"| `{rel.as_posix()}` | {human(size)} | `{sha256_short(path)}` |")
    tags = "、".join(row["tags"]) if row["tags"] else "—"
    description = row["description"] or "（平台未提供题目描述）"
    body = f"""# {row['name']}

| 项目 | 内容 |
| --- | --- |
| 题目名 | {row['name']} |
| 方向 | {row['category']} |
| 难度 | {row['difficulty'] or '未标注'} |
| 分值 | {row['value'] if row['value'] is not None else '未知'} |
| 平台题目 ID | {row['id']} |
| 解出人数 | {row['solves'] if row['solves'] is not None else '未知'} |
| 标签 | {tags} |
| 附件数量 | {len(row['files'])} |
| 附件总大小 | {human(row['size'])} |

## 题目描述

{description}

## 附件清单

| 文件 | 大小 | SHA-256（前 16 位） |
| --- | --- | --- |
{chr(10).join(file_lines)}

## 说明

- 题目类型：**附件题**（平台没有下发靶机地址，自动拉起容器失败也不影响做题）。
- 目录 `{target.name}` 下的文件即平台原始附件，未做任何改动。
- 原始数据来自 `challenges/{row['src'].name}/distfiles/`，元数据来自同目录的 `metadata.yml`。
"""
    (target / "题目信息.md").write_text(body, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Export DASCTF attachment challenges")
    parser.add_argument("--out", default=str(ROOT / "dasctf_attachments"))
    parser.add_argument("--label", default="", help="contest label, e.g. \"DASCTF 2026-11-07\"")
    parser.add_argument("--min-id", type=int, default=None, help="only challenges with this exercise_id or higher")
    parser.add_argument("--max-id", type=int, default=None, help="only challenges up to this exercise_id")
    parser.add_argument("--dry-run", action="store_true", help="list what would be copied")
    args = parser.parse_args()

    rows = collect()
    if args.min_id is not None:
        rows = [r for r in rows if r["id"] >= args.min_id]
    if args.max_id is not None:
        rows = [r for r in rows if r["id"] <= args.max_id]
    if args.min_id is not None:
        WITHOUT[:] = [w for w in WITHOUT if w["id"] >= args.min_id]
    if args.max_id is not None:
        WITHOUT[:] = [w for w in WITHOUT if w["id"] <= args.max_id]
    if args.min_id is not None or args.max_id is not None:
        low = args.min_id if args.min_id is not None else min(r["id"] for r in rows)
        high = args.max_id if args.max_id is not None else max(r["id"] for r in rows)
        present = {r["id"] for r in rows} | {w["id"] for w in WITHOUT}
        MISSING[:] = sorted(set(range(low, high + 1)) - present)
    if not rows:
        print("no attachment challenges found")
        return 1
    rows.sort(key=lambda r: (r["category"], -(r["value"] or 0), r["id"]))
    out = Path(args.out)
    print(f"{len(rows)} attachment challenge(s), {human(sum(r['size'] for r in rows))} total -> {out}")

    if args.dry_run:
        for row in rows:
            print(f"  {row['category']:<8} {row['id']:>6}  {row['name']}  ({human(row['size'])})")
        return 0

    out.mkdir(parents=True, exist_ok=True)
    written = []
    for row in rows:
        target = out / row["category"] / f"{row['id']}-{safe_name(row['name'])}"
        write_challenge(row, target)
        written.append((row, target))

    csv_path = out / "index.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "name", "category", "difficulty", "value", "solves", "files", "bytes", "folder"])
        for row, target in written:
            writer.writerow(
                [
                    row["id"],
                    row["name"],
                    row["category"],
                    row["difficulty"],
                    row["value"],
                    row["solves"],
                    len(row["files"]),
                    row["size"],
                    target.relative_to(out).as_posix(),
                ]
            )

    by_cat: dict[str, list] = {}
    for row, target in written:
        by_cat.setdefault(row["category"], []).append((row, target))
    title = f"{args.label} 附件题" if args.label else "DASCTF 附件题合集"
    lines = [
        f"# {title}",
        "",
        f"共 **{len(written)}** 道附件题，合计 **{human(sum(r['size'] for r, _ in written))}**。",
        "目录按方向分组，每道题一个子目录（`<平台ID>-<题目名>`），里面是原始附件 + `题目信息.md`。",
        "容器题 / 没有附件的纯 Web 题不在本合集中（平台没下发靶机地址的，已在题目信息里标注为附件题）。",
        "",
        "机器可读的清单位于 [`index.csv`](index.csv)。",
        "需要重新生成时运行 `uv run python scripts/export_dasctf_attachments.py`"
        "（只会补齐缺失/大小不符的文件，不会重复复制）。",
        "",
        "## 目录",
        "",
    ]
    for cat in sorted(by_cat):
        items = by_cat[cat]
        lines.append(f"- [{cat}](#{cat.lower()}) — {len(items)} 题，{human(sum(r['size'] for r, _ in items))}")
    lines.append("")
    for cat in sorted(by_cat):
        items = by_cat[cat]
        lines += [
            f'<a id="{cat.lower()}"></a>',
            f"## {cat}",
            "",
            "| 题目 | 难度 | 分值 | 附件 | 大小 | 目录 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for row, target in items:
            folder = target.relative_to(out).as_posix()
            desc = row["description"].replace("\n", " ").strip()
            if len(desc) > 40:
                desc = desc[:40] + "…"
            label = f"{row['name']}" + (f"（{desc}）" if desc else "")
            lines.append(
                f"| {label} | {row['difficulty'] or '—'} | {row['value'] if row['value'] is not None else '—'} "
                f"| {len(row['files'])} | {human(row['size'])} | [`{folder}`]({folder}) |"
            )
        lines.append("")
    if MISSING:
        lines += [
            "## 区间内没有本地数据的 ID",
            "",
            "这些 ID 在平台的赛事里存在，但本地没有抓到（多数是容器题，或拉取时赛事已关闭）：",
            "",
            "`" + ", ".join(str(i) for i in MISSING) + "`",
            "",
        ]
    if WITHOUT:
        lines += [
            "## 没有附件的题（未收录）",
            "",
            "这些题在平台上属于容器题或纯 Web 题，没有下发题目文件，所以不在本合集里：",
            "",
            "| 题目 | 方向 | 平台 ID | 平台下发的连接信息 |",
            "| --- | --- | --- | --- |",
        ]
        for item in sorted(WITHOUT, key=lambda r: (r["category"], r["id"])):
            conn = item["connection"].replace("|", r"\|") or "—"
            lines.append(f"| {item['name']} | {item['category']} | {item['id']} | `{conn}` |")
        lines.append("")
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"done: {out}  (README.md, index.csv, {len(written)} challenge folders)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
