#!/usr/bin/env python3
"""List the playbooks in /workspace/agent/skills and match them against text.

Playbooks are not auto-loaded: nothing runs them for you. This index exists so one
command answers "is there already a recipe for what I am looking at?" before you
spend 20 minutes rediscovering it.

    python3 tools/skills_index.py                      #全部列出
    python3 tools/skills_index.py --match 'Jetty %u002e'
    python3 tools/skills_index.py --match 'plugin_manifest' --limit 2
    python3 tools/skills_index.py --show jetty-utf8-traversal
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKILLS_DIR = Path("/workspace/agent/skills")
FALLBACK = Path(__file__).resolve().parent.parent / "skills"


def skills_root() -> Path:
    if SKILLS_DIR.exists():
        return SKILLS_DIR
    return FALLBACK


def parse_skill(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        _, _, rest = text.partition("---")
        front, sep, tail = rest.partition("\n---")
        if sep:
            body = tail
            for line in front.strip().splitlines():
                key, _, value = line.partition(":")
                if value:
                    meta[key.strip()] = value.strip().strip("'\"")
    title = meta.get("name") or path.parent.name
    summary = meta.get("when") or ""
    if not summary:
        for line in body.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith(("#", ">", "|")):
                summary = stripped
                break
    triggers = meta.get("triggers", "")
    return {
        "id": path.parent.name,
        "name": title,
        "when": summary[:200],
        "triggers": triggers,
        "path": str(path),
        "size": len(text),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="skills index")
    parser.add_argument("--match", help="keywords to match against id/name/when/triggers")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--show", help="print the full playbook for this skill id")
    args = parser.parse_args()

    root = skills_root()
    files = sorted(root.glob("*/SKILL.md"))
    if not files:
        print(f"no skills under {root}")
        return 1

    if args.show:
        for path in files:
            if path.parent.name == args.show:
                print(path.read_text(encoding="utf-8", errors="replace"))
                return 0
        print(f"no skill {args.show!r}; available: {[p.parent.name for p in files]}")
        return 2

    skills = [parse_skill(path) for path in files]
    if args.match:
        needle = args.match.lower()
        tokens = [token for token in re.split(r"[^0-9a-z\u4e00-\u9fff]+", needle) if len(token) > 2]
        scored: list[tuple[int, dict]] = []
        for skill in skills:
            haystack = f"{skill['id']} {skill['name']} {skill['when']} {skill['triggers']}".lower()
            score = sum(2 if token in haystack else 0 for token in tokens)
            if needle in haystack:
                score += 5
            if score:
                scored.append((score, skill))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
        if not scored:
            print(f"no playbook matched {args.match!r} — 说明这是自定义实现，按通用流程打")
            print("可用 playbook：" + ", ".join(skill["id"] for skill in skills))
            return 0
        for score, skill in scored[: args.limit]:
            print(f"[{score}] {skill['id']}  ({skill['size']}B)")
            print(f"    何时用：{skill['when']}")
            print(f"    读取：cat {skill['path']}")
        return 0

    for skill in skills:
        print(f"- {skill['id']}  ({skill['size']}B)")
        print(f"    {skill['when']}")
        print(f"    cat {skill['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
