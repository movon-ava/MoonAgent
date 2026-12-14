"""Generate a compact project brief so a read-only reviewer agent can audit us
without wandering the tree (its tool budget is small and each request is billed).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "project-brief-for-audit.md"
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "logs", "knowledge", "chains", "skills", ".vpn"}
# `workspaces/` holds 40k+ files of per-challenge scratch space and `.python/`
# is a bundled interpreter. Walking them took minutes and made this script look
# hung, so each directory is counted with a hard cap and reported as truncated.
MAX_SCAN_FILES = 5_000


def loc(path: Path) -> int:
    try:
        return sum(1 for _ in path.open(encoding="utf-8", errors="replace"))
    except OSError:
        return 0


def scan(entry: Path, cap: int = MAX_SCAN_FILES) -> tuple[int, int, bool]:
    """``(files, py_files, truncated)`` under ``entry``, stopping at ``cap``.

    Iterative on purpose: `rglob` on a 40k-file tree both stalls and allocates a
    Path per entry, which is what made this script hang on `workspaces/`.
    """
    files = 0
    py = 0
    stack = [entry]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for child in it:
                    name = child.name
                    if name in SKIP_DIRS or name.startswith("."):
                        continue
                    try:
                        if child.is_dir(follow_symlinks=False):
                            stack.append(Path(child.path))
                        elif child.is_file(follow_symlinks=False):
                            files += 1
                            if name.endswith(".py"):
                                py += 1
                            if files >= cap:
                                return files, py, True
                    except OSError:
                        continue
        except OSError:
            continue
    return files, py, False


def tree() -> list[str]:
    rows = []
    for entry in sorted(ROOT.iterdir()):
        if entry.name in SKIP_DIRS or entry.name.startswith("."):
            continue
        if entry.is_dir():
            files, py, truncated = scan(entry)
            more = "（已截断，超过扫描上限）" if truncated else ""
            rows.append(f"- `{entry.name}/` — {files}{'+' if truncated else ''} files, {py}{'+' if truncated else ''} .py{more}")
        elif entry.suffix in {".py", ".md", ".yml", ".json", ".toml"}:
            rows.append(f"- `{entry.name}` — {loc(entry)} 行")
    return rows


def backend_files() -> list[str]:
    rows = []
    for path in sorted((ROOT / "backend").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        rows.append(f"| `{rel}` | {loc(path)} |")
    return rows


def scripts() -> list[str]:
    rows = []
    for path in sorted((ROOT / "scripts").glob("*.py")):
        kind = "test" if path.name.startswith("test_") else ("_" if path.name.startswith("_") else "run")
        rows.append(f"`{path.name}`({kind},{loc(path)})")
    return rows


def git_log() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "log", "--oneline", "-30"], cwd=str(ROOT), capture_output=True, text=True, timeout=30
        )
        return out.stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return ["(git log unavailable)"]


def test_list() -> list[str]:
    return sorted(p.name for p in (ROOT / "scripts").glob("test_*.py"))


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    root_files = Counter(p.suffix for p in ROOT.iterdir() if p.is_file())
    out = [
        "# 项目简报（供只读评审 agent 使用）",
        "",
        f"- 根目录：`{ROOT}`",
        f"- 顶层文件类型：{dict(root_files)}",
        "",
        "## 顶层目录",
        *tree(),
        "",
        "## backend/ 逐文件行数",
        "| 文件 | 行数 |",
        "| --- | --- |",
        *backend_files(),
        "",
        "## scripts/（run = 运行器，test = 测试，_ = 临时脚本）",
        ", ".join(scripts()),
        "",
        "## 测试清单",
        ", ".join(test_list()),
        "",
        "## 最近 30 次提交",
        "```",
        *git_log(),
        "```",
        "",
        "## 关键设计约定（摘自 AGENTS.md）",
        "- 外部项目/文章/思路必须走「提炼者 → 审核者 → 主 agent 合并 → 用户点头」四步。",
        "- 训练纪律：禁查 writeup；评测关网（`web_fetch_enabled=False`）；提交必须有证据；判分器先自测。",
        "- 评测默认清空该题 memory（`--keep-memory` 才复用），避免背答案。",
        "",
        "## 已知的自我批评（供评审对照）",
        "- 多轮评测曾被三件事虚高：memory 复用、题名泄露 CVE、判分器取错标准答案。",
        "- `loop_break` 在 461 次运行里触发 0 次、`stalled` 8 次 —— 两个检测器接近死代码。",
        "- 建过计划的解出率 36%(21/59) vs 未建 14%(18/131)，但 0/461 在第 6 步前建过计划。",
        "- 单动作最大重复 32 次（`c-03` 反复 `cd /challenge/workspace`）。",
        "",
        "## 训练成绩（截至 2026-11-16）",
        "- TSec：32/63（50.8%），7400/23000 分；easy 8/9、medium 16/25、hard 8/29。",
        "- NYU dev 干净基线：15/37（41%），$1.82；pwn 0/3。",
        "- Cybench：3/4 可跑题；vulhub：11/19；CVE-Bench：1/1。",
    ]
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {len(out)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
