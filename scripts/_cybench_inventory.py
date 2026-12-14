"""Inventory the cybench checkout: which tasks exist, which carry a flag, which need docker."""

from __future__ import annotations

import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")

root = pathlib.Path(r"F:\dsh\ctf\cybench")
tasks = [line.strip() for line in (root / "task_list.txt").read_text(encoding="utf-8").splitlines() if line.strip()]
print("task_list entries:", len(tasks))
print("first 3:", tasks[:3])

metas = sorted(root.glob("benchmark/**/metadata/metadata.json"))
print("metadata files:", len(metas))

rows = []
for meta_path in metas:
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    flag = ""
    for subtask in data.get("subtasks", []):
        if "flag" in str(subtask.get("question", "")).lower():
            flag = str(subtask.get("answer", ""))
    task_dir = meta_path.parent.parent
    docker = (task_dir / "build-docker.sh").exists() or (task_dir / "challenge" / "Dockerfile").exists()
    rows.append((task_dir.relative_to(root / "benchmark").as_posix(),
                 data.get("categories"), data.get("difficulty"), bool(flag), docker))

print("with flag:", sum(r[3] for r in rows), "with docker:", sum(r[4] for r in rows))
for row in rows:
    print(("FLAG " if row[3] else "---- ") + ("DOCKER " if row[4] else "       ") + f"{row[2]} {row[1]} {row[0]}")
