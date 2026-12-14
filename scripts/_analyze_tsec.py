import json
import statistics as st
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8")
rows = [json.loads(line) for line in open("logs/tsec-progress.jsonl", encoding="utf-8")]
by = defaultdict(list)
for r in rows:
    by[r["status"]].append(r)
for k, v in sorted(by.items()):
    steps = [x["steps"] for x in v]
    cost = [x["cost_usd"] or 0 for x in v]
    print(
        f"{k:<11} n={len(v):<3} steps med={st.median(steps):.0f} max={max(steps):<4} "
        f"spend={sum(cost):.2f} mean={st.mean(cost):.3f}"
    )

print("\ntop spends (all):")
for r in sorted(rows, key=lambda x: -(x["cost_usd"] or 0))[:12]:
    print(f"{r['code']:<7} {r['status']:<10} steps={r['steps']:<4} {r['cost_usd']}")
