"""Ad-hoc: tabulate a tsec_run log (UTF-16 from PowerShell `*>` redirection)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

RAW = Path(sys.argv[1] if len(sys.argv) > 1 else "logs/tsec-full-20261115-2010.log")
raw = RAW.read_bytes()
try:
    text = raw.decode("utf-16")
except UnicodeError:
    text = raw.decode("utf-8", "replace")

HEAD = re.compile(r"^\[(\d+)/(\d+)\] (\S+) \((\S+) \S+, (\d+) flags\)")
DONE = re.compile(r"^第 \d+ 轮: (\w+) · (\d+) 步 · \$([\d.]+)")

rows: list[dict] = []
cur: dict | None = None
for line in (ln.strip() for ln in text.splitlines()):
    head = HEAD.match(line)
    if head:
        cur = {
            "n": head.group(1),
            "code": head.group(3),
            "level": head.group(4),
            "status": "running",
            "steps": 0,
            "cost": 0.0,
        }
        rows.append(cur)
        continue
    done = DONE.match(line)
    if done and cur is not None:
        cur["status"], cur["steps"], cur["cost"] = done.group(1), int(done.group(2)), float(done.group(3))
    elif line.startswith("第") and "超时" in line and cur is not None:
        cur["status"] = "timeout"

for r in rows:
    print(f"[{r['n']:>2}] {r['code']:<6} {r['level']:<6} {r['status']:<11} {r['steps']:>3} 步  ${r['cost']:.4f}")

finished = [r for r in rows if r["status"] != "running"]
solved = [r for r in finished if r["status"] == "flag_found"]
print(f"\ndone {len(finished)}/{len(rows)}  solved {len(solved)}  spend ${sum(r['cost'] for r in rows):.4f}")
