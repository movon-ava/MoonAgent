"""Lint the skill library: frontmatter contract, size budget, required sections.

Usage:
    python scripts/skill_lint.py [--dir skills] [--strict]

新旧两套标准：
  * 新技能（有 verify 或 triggers）= 硬约束：五段结构、字段合法、正文不超预算。
  * 旧技能（两者都空）= 只给 WARN，方便逐步补齐，不阻塞提交。

Exit code 1 when any error is reported.  Warnings do not fail unless --strict.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import skills as sk  # noqa: E402

# 事实型（某个产品/版本的具体利用）比程序型（打法）允许更长一点。
FACT_LIMIT = 1400
PROC_LIMIT = 1000
SECTIONS = ("## 适用", "## 步骤", "## 判据", "## 失败分支")
CONFIDENCE = {"verified", "reported", "suspect"}
# 这些 id 前缀的技能属于「事实型」：写着某个具体产品。
FACT_PREFIXES = ("web/", "pwn/", "re/", "crypto/", "misc/")


def _resolve(path: str, directory: Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else directory / p


def check_one(skill: sk.Skill, directory: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warns: list[str] = []
    legacy = not skill.verify.strip() and not skill.triggers
    sink = warns if legacy else errors

    stem = Path(skill.path).stem
    if skill.name.split("/")[-1] != stem:
        errors.append(f"id '{skill.name}' 与文件名 '{stem}' 不一致")
    if skill.confidence not in CONFIDENCE:
        errors.append(f"confidence '{skill.confidence}' 不在 {sorted(CONFIDENCE)}")

    if not legacy:
        if not skill.verify.strip():
            warns.append("缺少 verify：这条技能没有可执行的验证方法")
        if not skill.last_verified.strip():
            warns.append("缺少 last_verified：无法判断是否过期")
        if not skill.triggers:
            warns.append("triggers 为空，只有类别命中才会被推荐")

    is_fact = skill.name.startswith(FACT_PREFIXES)
    limit = FACT_LIMIT if is_fact else PROC_LIMIT
    size = len(skill.body)
    if size > limit:
        sink.append(f"正文 {size} 字符，超过{'事实型' if is_fact else '程序型'}上限 {limit}")

    path = _resolve(skill.path, directory)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 - lint reports, never raises
        errors.append(f"读不到文件 {path}：{exc}")
        return errors, warns
    missing = [s for s in SECTIONS if s not in raw]
    if missing:
        sink.append(f"缺少小节 {missing}")
    return errors, warns


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "skills"))
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    directory = Path(args.dir)
    library = sk.catalog(directory)
    if not library:
        print(f"no skills under {directory}")
        return 1

    n_err = n_warn = 0
    for skill in library:
        errors, warns = check_one(skill, directory)
        for msg in errors:
            n_err += 1
            print(f"ERROR {skill.name}: {msg}")
        for msg in warns:
            n_warn += 1
            print(f"WARN  {skill.name}: {msg}")

    print(f"\n{len(library)} skills, {n_err} errors, {n_warn} warnings, index {len(sk.index_text(''))} chars")
    if n_err:
        return 1
    if args.strict and n_warn:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
