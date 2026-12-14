"""Today's NYU CTF progress across result files."""

from __future__ import annotations

import glob
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

CUTOFF = 1794700000  # 2026-11-16 00:00 local-ish; earlier files are yesterday's
rows = []
for path in sorted(glob.glob("logs/nyu-run-*.json"), key=os.path.getmtime):
    if os.path.getmtime(path) < CUTOFF:
        continue
    for rec in json.load(open(path, encoding="utf-8")):
        rows.append(rec)

solved = sum(1 for r in rows if r.get("status") == "solved")
cost = sum(r.get("cost_usd") or 0 for r in rows)
steps = sum(r.get("steps") or 0 for r in rows)
for r in rows[-10:]:
    print(f"{r.get('task','')[:44]:<44} {r.get('status'):<9} steps={r.get('steps')} ${r.get('cost_usd')}")
print(f"\nTOTAL {solved}/{len(rows)} solved, {steps} steps, ${cost:.4f}")
