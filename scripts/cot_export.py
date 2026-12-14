"""Turn solver traces into readable chain-of-thought logs.

A trace is a JSONL of events: ``thinking`` / ``tool_call`` / ``tool_result`` /
``plan_injected`` / ``finish``. The platform UI shows none of it, and scrolling
raw JSONL by hand is useless, so this exporter renders one markdown file per
challenge that reads top to bottom: what the model thought, what it ran, what
came back.

    python scripts/cot_export.py                       # every trace in logs/
    python scripts/cot_export.py --code a-05            # only one challenge
    python scripts/cot_export.py --since 20261117       # only traces from a day
    python scripts/cot_export.py traces/x.jsonl --out logs/cot

Output goes to ``logs/cot/<code>-<stamp>.md`` by default and is deliberately
outside ``docs/``: it is working material, not a deliverable.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TRACE_NAME = re.compile(r"^trace-([a-z]+\d?-\d+)-")


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 12].rstrip() + " …[truncated]"


def _clip_block(text: str, limit: int) -> str:
    """Keep the head and the tail: a long dump is read for its edges."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    head = int(limit * 0.6)
    tail = limit - head - 40
    return f"{text[:head].rstrip()}\n…[{len(text) - limit} chars cut]…\n{text[-tail:].lstrip()}"


def _load(path: Path) -> tuple[dict, list[dict]]:
    meta: dict = {}
    events: list[dict] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not meta:
            for key in ("challenge", "code", "model", "started", "instance"):
                if event.get(key):
                    meta[key] = event[key]
        events.append(event)
    return meta, events


def _code_from_path(path: Path) -> str:
    # trace-a-05-deepseek-v4.1-flash-20261117-214925.jsonl -> a-05
    match = _TRACE_NAME.match(path.stem)
    if match:
        return match.group(1)
    return path.stem


def render(path: Path, *, thinking_chars: int, result_chars: int) -> str:
    meta, events = _load(path)
    code = str(meta.get("code") or meta.get("challenge") or _code_from_path(path))
    model = str(meta.get("model") or "")
    started = ""
    for event in events:
        if event.get("type") == "start":
            started = str(event.get("ts") or "")
            code = str(event.get("challenge") or code)
            model = str(event.get("model") or model)
            break
    lines = [
        f"# 思维链 · {code}",
        "",
        f"- trace：`{path.name}`",
        f"- 模型：`{model or '未知'}`" + (f" · 起始：`{started}`" if started else ""),
        f"- 事件数：{len(events)}",
        "",
        "> 这份文件是原始 JSONL 的可读版：💭 思考、▶ 命令、◀ 关键输出。",
        "> 长输出只留头尾；完整内容见 trace 本身与容器里的 `.tool-output/`。",
        "",
    ]
    step = 0
    flags: list[str] = []
    for event in events:
        kind = event.get("type")
        if kind == "thinking":
            step = int(event.get("step") or step)
            text = _clip_block(event.get("text") or event.get("content") or "", thinking_chars)
            if text:
                lines.append(f"### Step {step}")
                lines.append("")
                lines.append("```text")
                lines.append(text)
                lines.append("```")
                lines.append("")
        elif kind == "tool_call":
            step = int(event.get("step") or step)
            name = event.get("tool") or "?"
            args = event.get("args")
            shown = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)
            lines.append(f"**▶ `{name}`** · step {step}")
            lines.append("")
            lines.append("```text")
            lines.append(_clip(shown, 900))
            lines.append("```")
            lines.append("")
        elif kind == "tool_result":
            name = event.get("tool") or "?"
            text = str(event.get("result") or "")
            if not text:
                continue
            lines.append(f"**◀ `{name}`**")
            lines.append("")
            lines.append("```text")
            lines.append(_clip_block(text, result_chars))
            lines.append("```")
            lines.append("")
            if "flag{" in text and name == "submit_flag":
                flags.append(_clip(text, 120))
        elif kind == "finish":
            status = event.get("status") or event.get("result") or ""
            lines.append(f"---\n\n**结束**：`{status}`")
            lines.append("")
    if flags:
        lines.append("## 提交记录")
        lines.append("")
        lines.extend(f"- {item}" for item in flags)
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", nargs="*", help="trace 文件（默认 logs/trace-*.jsonl）")
    parser.add_argument("--code", default="", help="只看某个题号，如 a-05")
    parser.add_argument("--since", default="", help="只看文件名里含这段日期的 trace，如 20261117")
    parser.add_argument("--out", default="logs/cot", help="输出目录（默认 logs/cot）")
    parser.add_argument("--thinking-chars", type=int, default=4000)
    parser.add_argument("--result-chars", type=int, default=1200)
    args = parser.parse_args(argv[1:])

    paths = [Path(p) for p in args.traces] or sorted((ROOT / "logs").glob("trace-*.jsonl"))
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    for path in paths:
        if not path.exists():
            print(f"跳过（不存在）：{path}", file=sys.stderr)
            continue
        if args.since and args.since not in path.name:
            continue
        code = _code_from_path(path)
        if args.code and args.code not in code:
            continue
        text = render(path, thinking_chars=args.thinking_chars, result_chars=args.result_chars)
        stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
        target = out_dir / f"{code}-{stamp}.md"
        target.write_text(text, encoding="utf-8")
        written += 1
        print(f"{code:8s} -> {target.relative_to(ROOT)}  ({len(text)} chars)")
    if not written:
        print("没有匹配的 trace。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
