"""Ad-hoc: show the log lines for one challenge block."""

from __future__ import annotations

import sys
from pathlib import Path

LOG = Path("logs/tsec-full-20261115-2010.log")
code = sys.argv[1] if len(sys.argv) > 1 else "c-03"
raw = LOG.read_bytes()
try:
    lines = [ln.rstrip() for ln in raw.decode("utf-16").splitlines()]
except UnicodeError:
    lines = [ln.rstrip() for ln in raw.decode("utf-8", "replace").splitlines()]

starts = [i for i, ln in enumerate(lines) if f"] {code} (" in ln]
if not starts:
    print("not found")
    raise SystemExit(0)
begin = starts[0]
nxt = [i for i, ln in enumerate(lines) if ln.startswith("[") and i > begin]
end = nxt[0] if nxt else len(lines)
for ln in lines[begin:end][:20]:
    print(ln[:160])
