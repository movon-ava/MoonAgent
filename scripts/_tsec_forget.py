"""Ad-hoc: drop memory notes that came from an earlier TSec instance."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import memory  # noqa: E402

CODES = [arg.strip() for arg in sys.argv[1:] if arg.strip()]
if not CODES:
    print("usage: _tsec_forget.py <code> [code ...]")
    raise SystemExit(2)

cleared = 0
for code in CODES:
    path = memory.path_for(code)
    if path.exists():
        path.unlink()
        cleared += 1
        print(f"cleared {path.name}")
    marker = ROOT / "logs" / "tsec-work" / code / ".instance"
    if marker.exists():
        marker.unlink()
print(f"cleared {cleared} note file(s)")
