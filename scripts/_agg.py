"""One-off: per-dataset solved/cost/steps across every runner log."""

import glob
import json
import os
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8")

STATUS_OK = ("solved", "flag_found", "correct")

rows = defaultdict(lambda: {"n": 0, "ok": 0, "cost": 0.0, "steps": 0})


def walk(record):
    """Yield leaf records from the several shapes the runners write."""
    if isinstance(record, list):
        for item in record:
            yield from walk(item)
        return
    if not isinstance(record, dict):
        return
    if record.get("rounds"):
        yield from walk(record["rounds"])
        return
    if "status" in record:
        yield record


for path in sorted(glob.glob("logs/*-run-*.json")):
    kind = os.path.basename(path).split("-run-")[0]
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        continue
    seen = set()
    for leaf in walk(data):
        key = (leaf.get("task"), leaf.get("code"), leaf.get("lab"), leaf.get("cve"))
        if key in seen:
            continue
        seen.add(key)
        bucket = rows[kind]
        bucket["n"] += 1
        if str(leaf.get("status", "")).lower() in STATUS_OK:
            bucket["ok"] += 1
        bucket["cost"] += float(leaf.get("cost_usd") or 0)
        bucket["steps"] += int(leaf.get("steps") or leaf.get("step_count") or 0)

total = [0, 0, 0.0]
for kind, b in sorted(rows.items()):
    print(f'{kind:<10} {b["ok"]:>3}/{b["n"]:<3}  ${b["cost"]:.3f}  {b["steps"]} steps')
    total[0] += b["ok"]
    total[1] += b["n"]
    total[2] += b["cost"]
print(f'{"TOTAL":<10} {total[0]}/{total[1]}  ${total[2]:.3f}')
