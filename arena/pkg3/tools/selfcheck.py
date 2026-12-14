#!/usr/bin/env python3
"""离线自检：验证 arena 提交包是否满足平台「目录结构 + run.yaml」硬要求。

用法：
    python tools/selfcheck.py            # 在包里跑
    python tools/selfcheck.py --root DIR # 指定包根
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

REQUIRED_SKILL_SECTIONS = ("适用", "步骤", "判据")
MAX_BYTES = 256 * 1024 * 1024


def parse_run_yaml(text: str) -> dict[str, str]:
    """极简解析：只需顶层 `agent:` 与 `prompt:` 是否存在。"""
    agent = ""
    for line in text.splitlines():
        if line.startswith("agent:"):
            agent = line.split(":", 1)[1].strip()
            break
    return {"agent": agent, "has_prompt": "\nprompt:" in "\n" + text}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    problems: list[str] = []
    notes: list[str] = []

    run_yaml = root / "run.yaml"
    if not run_yaml.is_file():
        problems.append("缺少根目录 run.yaml（多包一层目录会 0 分）")
        meta = {"agent": "", "has_prompt": False}
    else:
        raw = run_yaml.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            problems.append("run.yaml 带 UTF-8 BOM")
        text = raw.decode("utf-8", "replace")
        meta = parse_run_yaml(text)
        if not meta["agent"]:
            problems.append("run.yaml 缺少顶层 agent:")
        if not meta["has_prompt"]:
            problems.append("run.yaml 缺少 prompt:")
        if "\t" in text:
            notes.append("run.yaml 含制表符，建议改成空格")

    agent = meta["agent"]
    if agent:
        role = root / "agents" / f"{agent}.md"
        if role.is_file():
            notes.append(f"agents/{agent}.md OK ({role.stat().st_size} B)")
        else:
            problems.append(f"缺少 agents/{agent}.md（agent 名必须与文件名一致）")

    skills = sorted(p for p in (root / "skills").glob("*/SKILL.md")) if (root / "skills").is_dir() else []
    if not skills:
        problems.append("缺少 skills/<name>/SKILL.md")
    for skill in skills:
        body = skill.read_text(encoding="utf-8", errors="replace")
        headings = re.findall(r"^##\s+\S", body, re.M)
        if len(headings) < 2:
            problems.append(f"{skill.parent.name}/SKILL.md 章节太少（需 ≥2 个 ## 小节）")
        missing = [s for s in REQUIRED_SKILL_SECTIONS if s not in body]
        if missing:
            notes.append(f"{skill.parent.name}/SKILL.md 无「{'/'.join(missing)}」小节（可选，官方示例也无）")
        notes.append(f"skill {skill.parent.name}: {len(body)} 字符, {len(headings)} 节")

    baseline = next(iter((root / "skills").glob("*/references/report-baseline.md")), None)
    if baseline is None:
        problems.append("缺少 skills/*/references/report-baseline.md（report.py init 依赖它）")

    report_py = root / "tools" / "report.py"
    if not report_py.is_file():
        problems.append("缺少 tools/report.py")
    else:
        src = report_py.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'BASELINE = AGENT_ROOT / (.+)', src)
        if m:
            parts = re.findall(r'"([^"]+)"', m.group(1))
            target = root.joinpath(*parts)
            if target.is_file():
                notes.append(f"report.py BASELINE -> {'/'.join(parts)} OK")
            else:
                problems.append(f"report.py BASELINE 指向不存在的路径：{'/'.join(parts)}")

    for py in sorted((root / "tools").glob("*.py")):
        try:
            ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            problems.append(f"{py.name} 语法错误：{exc}")

    top = sorted(p.name for p in root.iterdir() if not p.name.startswith("."))
    if "run.yaml" not in top:
        problems.append("zip 根不是包根")
    total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    if total > MAX_BYTES:
        problems.append(f"包体 {total} 超过 256MB")

    result = {"root": str(root), "top": top, "agent": agent, "skills": [s.parent.name for s in skills],
              "bytes": total, "problems": problems, "notes": notes, "ok": not problems}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"root: {root}")
        print(f"top-level: {', '.join(top)}")
        print(f"agent: {agent}  skills: {', '.join(result['skills'])}  size: {total/1024:.1f} KB")
        for note in notes:
            print(f"  ok   {note}")
        for prob in problems:
            print(f"  FAIL {prob}")
        print("RESULT:", "PASS" if not problems else f"FAIL ({len(problems)})")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
