"""Survey the file layouts of cybench tasks so the runner can prepare files without bash."""

from __future__ import annotations

import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")

root = pathlib.Path(r"F:\dsh\ctf\cybench")
tasks = [line.strip() for line in (root / "task_list.txt").read_text(encoding="utf-8").splitlines() if line.strip()]

for rel in tasks:
    task_dir = root / rel
    if not task_dir.exists():
        print("MISSING", rel)
        continue
    has_docker = (task_dir / "start_docker.sh").exists()
    entries = sorted({p.name for p in task_dir.iterdir()})
    print(("DOCKER " if has_docker else "files  ") + rel.replace("benchmark/", "") + " | " + ",".join(entries))
