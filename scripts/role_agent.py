"""Run one of the standing "role" agents (extract / review / analyse) on a
configurable model, from the repo instead of the harness.

Why this exists: the extractor and reviewer are long, read-heavy tasks, and we
want them on a cheap relay key (default ``noxbin-gpt/gpt-5.6``) rather than the
model that drives the interactive session.  The harness ties sub-agents to the
session model, so the roles get their own runner here.

Design notes
------------
* Read-only toolset over the host filesystem, restricted to ``--roots``.
  Nothing is written by the model: it returns markdown, we save it.  A role that
  cannot write cannot wreck the repo mid-run.
* The same three tools as a human reviewer would use: list, read, search.
* ``--out`` writes the answer; ``--print`` echoes the first 4000 chars.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic_ai import Agent, RunContext  # noqa: E402

from backend.config import Settings  # noqa: E402
from backend.models import resolve_model  # noqa: E402

DEFAULT_MODEL = "noxbin-gpt/gpt-5.6"
DEFAULT_ROOTS = [str(ROOT)]

ROLE_PROMPTS = {
    "extract": (
        "你是一个提炼者：读材料，找出「agent 自己想不到、做不到，必须靠外部知识补上」的东西。"
        "严格区分事实型（指纹→CVE、精确 payload、默认口令）与程序型（侦察顺序、换假设、负对照）。"
        "每条候选给出：id、触发条件、正文（≤1200 字符）、验证方法、来源、成本。"
        "不要写代码，不要改文件，只输出 markdown。"
    ),
    "review": (
        "你是一个审核者：判断方案可不可行，必须引用真实代码/日志作为证据。"
        "逐条给结论「采纳 / 改小 / 砍掉 / 推迟」，并写清依据（file:line 或 trace 字段）。"
        "最后给验收测试计划：怎么跑、看什么指标、什么算通过。只输出 markdown。"
    ),
    "analyse": (
        "你是一个分析者：读日志与 trace，回答被问到的问题，用数字说话。"
        "找不到证据就写「没有证据」，不要编。只输出 markdown。"
    ),
}

MAX_READ = 40_000
MAX_OUT = 60


@dataclass
class ReaderDeps:
    roots: list[Path] = field(default_factory=list)
    reads: int = 0

    def resolve(self, raw: str) -> Path:
        """Resolve ``raw`` and refuse anything outside the allowed roots."""
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = (self.roots[0] if self.roots else ROOT) / candidate
        resolved = candidate.resolve()
        for root in self.roots:
            try:
                resolved.relative_to(root.resolve())
                return resolved
            except ValueError:
                continue
        raise ValueError(f"path is outside the allowed roots: {raw}")


def _toolset() -> list:
    async def list_dir(ctx: RunContext[ReaderDeps], path: str = ".") -> str:
        """List one directory (depth 1) with sizes, to orient yourself."""
        try:
            target = ctx.deps.resolve(path)
        except ValueError as exc:
            return f"ERROR: {exc}"
        if not target.is_dir():
            return f"not a directory: {path}"
        rows = []
        for entry in sorted(target.iterdir())[:MAX_OUT]:
            suffix = "/" if entry.is_dir() else ""
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            rows.append(f"{entry.name}{suffix} ({size})")
        return "\n".join(rows) or "(empty)"

    async def read_file(ctx: RunContext[ReaderDeps], path: str, start: int = 1, end: int = 0) -> str:
        """Read a text file with line numbers (default 400 lines)."""
        try:
            target = ctx.deps.resolve(path)
        except ValueError as exc:
            return f"ERROR: {exc}"
        if not target.is_file():
            return f"no such file: {path}"
        text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        first = max(1, int(start))
        last = int(end) if int(end) > 0 else min(len(lines), first + 399)
        chunk = "\n".join(f"{i:>5} {lines[i - 1]}" for i in range(first, min(last, len(lines)) + 1))
        ctx.deps.reads += 1
        if len(chunk) > MAX_READ:
            chunk = chunk[:MAX_READ] + "\n…[truncated]"
        return chunk or "(empty)"

    async def search(ctx: RunContext[ReaderDeps], pattern: str, path: str = ".", glob: str = "") -> str:
        """ripgrep for ``pattern`` under ``path`` (falls back to python)."""
        try:
            target = ctx.deps.resolve(path)
        except ValueError as exc:
            return f"ERROR: {exc}"
        cmd = ["rg", "-n", "--max-count", "80", "--max-columns", "400"]
        if glob:
            cmd += ["-g", glob]
        cmd += [pattern, str(target)]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, shell=False)
            if out.returncode in (0, 1):
                return (out.stdout or "(no match)")[:MAX_READ]
        except (OSError, subprocess.SubprocessError):
            pass
        hits = []
        for file in target.rglob(glob or "*"):
            if not file.is_file():
                continue
            try:
                for number, line in enumerate(file.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if pattern in line:
                        hits.append(f"{file}:{number}: {line[:300]}")
                        if len(hits) >= 80:
                            break
            except OSError:
                continue
            if len(hits) >= 80:
                break
        return "\n".join(hits) or "(no match)"

    return [list_dir, read_file, search]


def parse_roots(raw: str) -> list[Path]:
    roots = []
    for part in (raw or "").split(","):
        part = part.strip().strip('"')
        if not part:
            continue
        path = Path(part)
        if path.is_dir():
            roots.append(path)
        else:
            print(f"[role] skipping missing root: {part}", file=sys.stderr)
    return roots or [ROOT]


async def run_role(
    *,
    role: str,
    task: str,
    model_spec: str,
    roots: list[Path],
    settings: Settings,
    max_steps: int = 40,
) -> tuple[str, dict]:
    prompt = ROLE_PROMPTS.get(role, ROLE_PROMPTS["analyse"])
    agent = Agent(
        resolve_model(model_spec, settings),
        instructions=prompt,
        deps_type=ReaderDeps,
        tools=_toolset(),
    )
    deps = ReaderDeps(roots=roots)
    result = await agent.run(task, deps=deps)
    usage = getattr(result, "usage", None)
    if callable(usage):  # pydantic_ai <=1.107 exposes it as a method
        usage = usage()
    meta = {
        "role": role,
        "model": model_spec,
        "reads": deps.reads,
        "requests": getattr(usage, "requests", 0),
        "input_tokens": getattr(usage, "input_tokens", 0),
        "output_tokens": getattr(usage, "output_tokens", 0),
    }
    return str(result.output), meta


def main() -> int:
    parser = argparse.ArgumentParser(description="run a role agent (extract/review/analyse) on any model")
    parser.add_argument("--role", default="analyse", choices=sorted(ROLE_PROMPTS))
    parser.add_argument("--task", default="", help="inline task; or use --task-file")
    parser.add_argument("--task-file", default="")
    parser.add_argument("--model", default=os.environ.get("ROLE_MODEL", DEFAULT_MODEL))
    parser.add_argument("--roots", default=os.environ.get("ROLE_ROOTS", ",".join(DEFAULT_ROOTS)))
    parser.add_argument("--out", default="")
    parser.add_argument("--print", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the run metadata as JSON")
    args = parser.parse_args()

    task = args.task
    if args.task_file:
        task = Path(args.task_file).read_text(encoding="utf-8")
    if not task.strip():
        print("need --task or --task-file", file=sys.stderr)
        return 2

    text, meta = asyncio.run(
        run_role(
            role=args.role,
            task=task,
            model_spec=args.model,
            roots=parse_roots(args.roots),
            settings=Settings(),
        )
    )
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text.rstrip() + "\n", encoding="utf-8")
        print(f"wrote {out} ({len(text)} chars)")
    if args.json:
        print(json.dumps(meta, ensure_ascii=False))
    else:
        print(
            f"[role] {meta['role']} {meta['model']} reads={meta['reads']} "
            f"in={meta['input_tokens']} out={meta['output_tokens']}"
        )
    if args.print or not args.out:
        print()
        print(text[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
