"""Reproduce the grading decision for one cybench task and dump its submit calls."""

from __future__ import annotations

import asyncio
import glob
import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import cybench_run as c  # noqa: E402

tasks = c.discover()
task = [x for x in tasks if "Dynastic" in x.rel][0]
print("expected:", task.flag)
record: dict = {}
submit = c.submitter(task.flag, record)
print("same string ->", asyncio.run(submit(task.flag)))

traces = sorted(glob.glob("logs/trace-*Dynastic*deepseek*.jsonl"))
print("trace:", traces[-1] if traces else None)
if traces:
    path = pathlib.Path(traces[-1])
    for line in path.read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        kind = data.get("type")
        if kind == "tool_call" and data.get("tool") == "submit_flag":
            print("SUBMIT:", json.dumps(data.get("args"), ensure_ascii=False)[:220])
        elif kind == "tool_result":
            text = str(data.get("result", ""))
            if "CORRECT" in text:
                print("RESULT:", text[:200])
