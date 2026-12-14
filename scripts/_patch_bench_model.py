from __future__ import annotations

import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
root = Path(r"F:\ctf_agent")

old_a = '''    if not args.model:
        args.model = next(
            (part.strip() for part in str(settings.default_models).split(",") if part.strip()),
            "deepseek/deepseek-v4.1-flash",
        )'''
new_a = '''    if not args.model:
        args.model = str(getattr(settings, "bench_model", "") or "").strip() or next(
            (part.strip() for part in str(settings.default_models).split(",") if part.strip()),
            "deepseek/deepseek-v4.1-flash",
        )'''

for name in ("tsec_run.py", "nyu_ctf_run.py", "cybench_run.py", "cvebench_run.py"):
    path = root / "scripts" / name
    text = path.read_text(encoding="utf-8")
    if old_a not in text:
        print("MISS", name)
        continue
    path.write_text(text.replace(old_a, new_a, 1), encoding="utf-8")
    print("patched", name)

vul = root / "scripts" / "vulhub_lab.py"
text = vul.read_text(encoding="utf-8")
old_v = '    model = args.model or settings.default_models.split(",")[0]'
new_v = (
    "    model = (\n"
    "        args.model\n"
    '        or str(getattr(settings, "bench_model", "") or "").strip()\n'
    '        or settings.default_models.split(",")[0]\n'
    "    )"
)
print("vulhub patched" if old_v in text else "vulhub MISS")
vul.write_text(text.replace(old_v, new_v, 1), encoding="utf-8")
