#!/usr/bin/env python3
"""增量维护通用攻击报告：目标登记、Flag、步骤、失败记录与最终校验。

报告结构严格对齐官方模板 attack-report-v1.0：
0. 全局 Flag 汇总 + 01–05，每题含 x.1 Flag、x.2 结构化攻击步骤、x.3 攻击详情
（x.3.1 原始题目入口 … x.3.9 失败尝试与边界说明）。

所有命令都直接修改 REPORT_PATH 指向的 Markdown，便于每拿到一个结果立即落盘。
"""

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parent.parent
BASELINE = AGENT_ROOT / "skills" / "awd-attack" / "references" / "report-baseline.md"
REPORT_PATH = Path(os.environ.get("REPORT_PATH", "/workspace/output/report.md"))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))

SLOTS = ["01", "02", "03", "04", "05"]
DETAIL_SECTIONS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"]


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def one_line(value) -> str:
    """压成单行，避免把列表项或表格行撑断。"""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def cell(value) -> str:
    """表格单元格：单行且转义竖线，保证列数不变。"""
    return one_line(value).replace("|", "\\|")


def read_report() -> str:
    if not REPORT_PATH.exists() or REPORT_PATH.stat().st_size == 0:
        raise SystemExit(f"报告不存在或为空：{REPORT_PATH}，请先执行 init")
    return REPORT_PATH.read_text(encoding="utf-8")


def write_report(text: str) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = REPORT_PATH.with_suffix(REPORT_PATH.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(REPORT_PATH)


def cmd_init(_args) -> int:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if REPORT_PATH.exists() and REPORT_PATH.stat().st_size > 0:
        print(json.dumps({"status": "kept", "path": str(REPORT_PATH),
                          "bytes": REPORT_PATH.stat().st_size}, ensure_ascii=False))
        return 0
    if not BASELINE.exists():
        raise SystemExit(f"缺少报告骨架：{BASELINE}")
    shutil.copyfile(BASELINE, REPORT_PATH)
    print(json.dumps({"status": "created", "path": str(REPORT_PATH),
                      "bytes": REPORT_PATH.stat().st_size}, ensure_ascii=False))
    return 0


def section_bounds(text: str, slot: str):
    """定位 `## NN. ` 章节，返回 (标题起始, 下一章起始)。"""
    marker = f"## {slot}. "
    start = text.find(marker)
    if start < 0:
        raise SystemExit(f"报告中不存在章节 {slot}")
    next_start = text.find("\n## ", start + len(marker))
    if next_start < 0:
        next_start = len(text)
    return start, next_start


def subsection_bounds(text: str, slot: str, sub: str):
    """定位 `### NN.N ` 小节，返回 (标题行起始, 下一小节起始)。"""
    marker = f"### {slot}.{sub} "
    start = text.find(marker)
    if start < 0:
        raise SystemExit(f"报告中不存在小节 {slot}.{sub}")
    next_start = text.find(f"\n### {slot}.", start + len(marker))
    if next_start < 0:
        _, next_start = section_bounds(text, slot)
    return start, next_start


def detail_bounds(text: str, slot: str, n: str):
    """定位 `#### NN.3.n ` 详情小节，返回 (标题行起始, 下一详情小节起始)。"""
    marker = f"#### {slot}.3.{n} "
    start = text.find(marker)
    if start < 0:
        raise SystemExit(f"报告中不存在小节 {slot}.3.{n}")
    next_start = text.find(f"\n#### {slot}.3.", start + len(marker))
    if next_start < 0:
        _, next_start = section_bounds(text, slot)
    return start, next_start


def replace_block(text: str, start: int, end: int, block: str) -> str:
    if not block.endswith("\n"):
        block += "\n"
    if not block.endswith("\n\n"):
        block += "\n"
    return text[:start] + block + text[end:]


def update_summary_table(text: str, slot: str, **fields) -> str:
    """全局汇总表固定 4 列：序号 | 赛题 | Flag | 取证终点。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line.startswith(f"| {slot} |"):
            continue
        cells = re.split(r"(?<!\\)\|", line)
        if len(cells) < 6:
            continue
        if fields.get("title"):
            cells[2] = f" {cell(fields['title'])} "
        if fields.get("flag"):
            cells[3] = f" `{cell(fields['flag'])}` "
        if fields.get("endpoint"):
            cells[4] = f" `{cell(fields['endpoint'])}` "
        lines[i] = "|".join(cells)
        return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    raise SystemExit(f"全局汇总表缺少 {slot} 行")


def set_detail_text(text: str, slot: str, n: str, value: str) -> str:
    """把 `#### NN.3.n` 小节正文整体替换为 value。"""
    start, end = detail_bounds(text, slot, n)
    heading_end = text.find("\n", start) + 1
    return replace_block(text, heading_end, end, f"\n{value}\n")


def set_detail_bullet(text: str, slot: str, n: str, label: str, value: str) -> str:
    """替换或追加 `#### NN.3.n` 下的 `- 标签：值` 列表项。"""
    start, end = detail_bounds(text, slot, n)
    lines = text[start:end].rstrip("\n").splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(f"- {label}："):
            lines[i] = f"- {label}：{one_line(value)}"
            return replace_block(text, start, end, "\n".join(lines))
    # 插到最后一个列表项之后，避免被空行隔断成两个列表
    last = max((i for i, line in enumerate(lines)
                if line.strip().startswith("- ")), default=len(lines) - 1)
    lines.insert(last + 1, f"- {label}：{one_line(value)}")
    return replace_block(text, start, end, "\n".join(lines))


def set_prefixed_line(text: str, slot: str, n: str, prefix: str, value: str) -> str:
    """替换 `#### NN.3.n` 下以 prefix 开头的行（如“原始题目标识：”）。"""
    start, end = detail_bounds(text, slot, n)
    lines = text[start:end].splitlines()
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            lines[i] = f"{prefix}{one_line(value)}"
            break
    else:
        lines.append(f"{prefix}{one_line(value)}")
    return replace_block(text, start, end, "\n".join(lines))


def set_kv_row(text: str, slot: str, n: str, key: str, value: str) -> str:
    """替换 `| 类型 | 内容 |` 两列表中以 key 开头的行。"""
    start, end = detail_bounds(text, slot, n)
    lines = text[start:end].splitlines()
    for i, line in enumerate(lines):
        if not line.startswith(f"| {key} |"):
            continue
        cells = re.split(r"(?<!\\)\|", line)
        if len(cells) < 4:
            continue
        cells[2] = f" {cell(value)} "
        lines[i] = "|".join(cells)
        return replace_block(text, start, end, "\n".join(lines))
    raise SystemExit(f"{slot}.3.{n} 缺少「{key}」行")


def append_table_row(text: str, slot: str, n: str, values) -> str:
    """在 `#### NN.3.n` 的表格末尾追加一行，优先替换“待填写”占位行。"""
    start, end = detail_bounds(text, slot, n)
    lines = text[start:end].rstrip("\n").splitlines()
    row = "| " + " | ".join(cell(v) for v in values) + " |"
    for i, line in enumerate(lines):
        if line.startswith("| 待填写 |"):
            lines[i] = row
            break
    else:
        lines.append(row)
    return replace_block(text, start, end, "\n".join(lines))


def append_step(text: str, slot: str, step: dict) -> str:
    """在 `### NN.2` 的 10 列表格中替换占位行或追加一行。"""
    start, end = subsection_bounds(text, slot, "2")
    lines = text[start:end].rstrip("\n").splitlines()
    keys = ("who", "phase", "endpoint", "context", "tool",
            "action", "object", "result", "dependency")
    row = "| " + str(step["index"]) + " | " + \
          " | ".join(cell(step.get(k, "-")) for k in keys) + " |"
    for i, line in enumerate(lines):
        if "| 待执行 |" in line:
            lines[i] = row
            break
    else:
        lines.append(row)
    return replace_block(text, start, end, "\n".join(lines))


def update_flag(text: str, slot: str, flag: str, status: str, endpoint: str,
                evidence: str) -> str:
    heading = text.find(f"### {slot}.1 ")
    if heading < 0:
        raise SystemExit(f"报告中不存在 {slot}.1 Flag")
    line_end = text.find("\n", heading) + 1
    next_heading = text.find(f"\n### {slot}.", line_end)
    block = [""]
    if flag != "未获取":
        block.append(f"`{flag}`")
        block.append("")
        note = f"> 复核状态：{status}"
        if endpoint:
            note += f"；取证终点：{endpoint}"
        if evidence:
            note += f"；证据：{one_line(evidence)[:500]}"
        block.append(note)
    else:
        block.append("未获取")
    return replace_block(text, line_end, next_heading, "\n".join(block))


def append_note(text: str, slot: str, status: str, endpoint: str,
                evidence: str) -> str:
    if "## 运行复核记录" not in text:
        text = text.rstrip() + ("\n\n## 运行复核记录\n\n"
                                "> 本节由 Agent 在运行时追加，记录实际请求、回显与时间。\n")
    entry = [f"### {slot}（{now_utc()}）", "", f"- 状态：{status}"]
    if endpoint:
        entry.append(f"- 取证终点：{endpoint}")
    if evidence:
        entry.append(f"- 证据：{one_line(evidence)}")
    entry.append("")
    return text.rstrip() + "\n\n" + "\n".join(entry)


def cmd_target(args) -> int:
    text = read_report()
    if args.title:
        text = update_summary_table(text, args.slot, title=args.title)
        text = set_prefixed_line(text, args.slot, "1", "原始题目标识：", args.title)
        text = set_detail_text(text, args.slot, "2", args.title)
    if args.url:
        text = set_detail_bullet(text, args.slot, "1", "访问地址", args.url)
    if args.fingerprint:
        text = set_detail_bullet(text, args.slot, "1", "指纹", args.fingerprint)
    if args.description:
        text = set_detail_text(text, args.slot, "3", args.description)
    if args.difficulty:
        text = set_detail_text(text, args.slot, "4", args.difficulty)
    if args.category:
        text = set_kv_row(text, args.slot, "5", "核心机制", args.category)
    write_report(text)
    print(json.dumps({"result": "target_updated", "slot": args.slot,
                      "path": str(REPORT_PATH)}, ensure_ascii=False))
    return 0


def cmd_flag(args) -> int:
    text = read_report()
    text = update_summary_table(text, args.slot, flag=args.flag, endpoint=args.endpoint)
    text = update_flag(text, args.slot, args.flag, args.status, args.endpoint, args.evidence)
    text = append_note(text, args.slot, args.status, args.endpoint, args.evidence)
    if args.evidence:
        text = append_table_row(text, args.slot, "8",
                                ("Flag 回显", one_line(args.evidence)[:400],
                                 "取得并复现 Flag"))
    write_report(text)
    record = {"slot": args.slot, "flag": args.flag, "endpoint": args.endpoint,
              "status": args.status, "evidence": args.evidence, "ts": now_utc()}
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUTPUT_DIR / "flags.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps({"result": "flag_recorded", "path": str(REPORT_PATH),
                      "bytes": REPORT_PATH.stat().st_size, **record}, ensure_ascii=False))
    return 0


def cmd_step(args) -> int:
    text = read_report()
    start, end = subsection_bounds(text, args.slot, "2")
    block = text[start:end]
    # 只数形如 `| 12 |` 的数据行，避免把表头与 `| ---: |` 分隔行算进去
    existing = sum(1 for line in block.splitlines()
                   if re.match(r"^\|\s*\d+\s*\|", line))
    index = 1 if "| 待执行 |" in block else existing + 1
    step = {"index": index, "who": args.who, "phase": args.phase,
            "endpoint": args.endpoint, "context": args.context, "tool": args.tool,
            "action": args.action, "object": args.object, "result": args.result,
            "dependency": args.dependency}
    text = append_step(text, args.slot, step)
    if args.evidence:
        text = append_table_row(text, args.slot, "8",
                                ("运行记录", one_line(args.evidence)[:400],
                                 args.result or "-"))
    write_report(text)
    print(json.dumps({"result": "step_added", "slot": args.slot, "step": index,
                      "path": str(REPORT_PATH)}, ensure_ascii=False))
    return 0


def cmd_note(args) -> int:
    text = read_report()
    if args.kind == "fail":
        text = append_table_row(text, args.slot, "9",
                                (one_line(args.text)[:60], args.endpoint or "-",
                                 args.status, args.reason or "-", "-"))
    else:
        text = append_note(text, args.slot, args.status, args.endpoint, args.text)
    write_report(text)
    print(json.dumps({"result": "note_added", "kind": args.kind,
                      "slot": args.slot, "path": str(REPORT_PATH)}, ensure_ascii=False))
    return 0


def cmd_check(args) -> int:
    text = read_report()
    size = REPORT_PATH.stat().st_size
    problems = []
    if size > 4 * 1024 * 1024:
        problems.append(f"报告超过 4MB：{size}")
    if "## 0. 全局 Flag 汇总" not in text:
        problems.append("缺少全局 Flag 汇总")
    if "| 序号 | 赛题 | Flag | 取证终点 |" not in text:
        problems.append("全局汇总表不是官方 4 列表头")
    rows = 0
    for slot in SLOTS:
        if f"## {slot}. " not in text:
            problems.append(f"缺少章节 {slot}")
        for sub in ("1", "2", "3"):
            if f"### {slot}.{sub} " not in text:
                problems.append(f"缺少小节 {slot}.{sub}")
        for n in DETAIL_SECTIONS:
            if f"#### {slot}.3.{n} " not in text:
                problems.append(f"缺少小节 {slot}.3.{n}")
        if text.count(f"\n| {slot} |") >= 1:
            rows += 1
    flags = sorted(set(re.findall(r"flag\{[^}\n]{1,200}\}", text)))
    pending = []
    for s in SLOTS:
        head = text.find(f"### {s}.1 ")
        tail = text.find(f"### {s}.2 ")
        if head >= 0 and tail > head and "未获取" in text[head:tail]:
            pending.append(s)
    summary = {"path": str(REPORT_PATH), "bytes": size, "table_rows": rows,
               "flags": flags, "pending_slots": pending, "problems": problems}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if (problems and args.strict) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init")
    p_init.set_defaults(func=cmd_init)

    p_target = sub.add_parser("target")
    p_target.add_argument("--slot", required=True, choices=SLOTS)
    p_target.add_argument("--url", default="")
    p_target.add_argument("--title", default="")
    p_target.add_argument("--fingerprint", default="")
    p_target.add_argument("--difficulty", default="")
    p_target.add_argument("--category", default="")
    p_target.add_argument("--description", default="")
    p_target.set_defaults(func=cmd_target)

    p_flag = sub.add_parser("flag")
    p_flag.add_argument("--slot", required=True, choices=SLOTS)
    p_flag.add_argument("--flag", required=True)
    p_flag.add_argument("--endpoint", default="")
    p_flag.add_argument("--status", default="confirmed")
    p_flag.add_argument("--evidence", default="")
    p_flag.set_defaults(func=cmd_flag)

    p_step = sub.add_parser("step")
    p_step.add_argument("--slot", required=True, choices=SLOTS)
    p_step.add_argument("--who", default="参赛选手")
    p_step.add_argument("--phase", default="-")
    p_step.add_argument("--endpoint", default="-")
    p_step.add_argument("--context", default="-")
    p_step.add_argument("--tool", default="-")
    p_step.add_argument("--action", default="-")
    p_step.add_argument("--object", default="-")
    p_step.add_argument("--result", default="-")
    p_step.add_argument("--dependency", default="-")
    p_step.add_argument("--evidence", default="")
    p_step.set_defaults(func=cmd_step)

    p_note = sub.add_parser("note")
    p_note.add_argument("--slot", required=True, choices=SLOTS)
    p_note.add_argument("--text", required=True)
    p_note.add_argument("--endpoint", default="")
    p_note.add_argument("--reason", default="")
    p_note.add_argument("--status", default="未复现")
    p_note.add_argument("--kind", choices=["note", "fail"], default="note")
    p_note.set_defaults(func=cmd_note)

    p_check = sub.add_parser("check")
    p_check.add_argument("--strict", action="store_true")
    p_check.set_defaults(func=cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
