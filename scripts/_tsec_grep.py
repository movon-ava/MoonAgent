"""Ad-hoc: show interesting lines from a tsec_run log (UTF-16 from PowerShell)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

LOG = Path(sys.argv[1] if len(sys.argv) > 1 else "logs/tsec-full-20261115-2035.log")
PATTERN = sys.argv[2] if len(sys.argv) > 2 else r"Error|error 0 步|第 \d+ 轮|TARGET DOWN|BLOCKED"

raw = LOG.read_bytes()
try:
    text = raw.decode("utf-16")
except UnicodeError:
    text = raw.decode("utf-8", "replace")

for line in text.splitlines():
    stripped = line.strip()
    if re.search(PATTERN, stripped):
        print(stripped[:160])
