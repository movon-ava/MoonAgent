"""Report which CTF tools a sandbox image actually provides.

    uv run python scripts/check_sandbox_tools.py                 # default image
    uv run python scripts/check_sandbox_tools.py --image ctf-sandbox:tools

Exit code is 1 when a *required* tool is missing, so it can gate an image
rebuild. Python modules are probed through the container's own interpreter.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

BINARIES = [
    "node", "npm", "7z", "pdftotext", "pdfimages", "upx", "fcrackzip", "bkcrack",
    "zsteg", "steghide", "binwalk", "john", "hashcat", "exiftool", "tshark",
    "sox", "convert", "fls", "r2", "gdb", "patchelf", "qemu-x86_64", "go",
    "rustc", "cargo", "volatility3", "unzip", "sqlmap", "nmap", "socat",
]

MODULES = [
    "pwn", "Crypto", "z3", "angr", "capstone", "unicorn", "fpylll", "sympy",
    "numpy", "scipy", "PIL", "pypdf", "fitz", "cv2", "pyzbar", "volatility3",
]

REQUIRED = {
    "node", "7z", "pdftotext", "upx", "fcrackzip", "bkcrack", "zsteg",
    "steghide", "binwalk", "john", "hashcat", "exiftool", "tshark", "r2",
    "gdb", "go", "unzip",
}

SCRIPT = """\
for t in {bins}; do
  if command -v "$t" >/dev/null 2>&1; then echo "BIN OK $t"; else echo "BIN MISSING $t"; fi
done
python3 - <<'PY'
import importlib, sys
for m in "{mods}".split():
    try:
        importlib.import_module(m)
        print("PY OK " + m)
    except Exception:
        print("PY MISSING " + m)
PY
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", default="ctf-sandbox:latest")
    ap.add_argument("--quiet", action="store_true", help="only list what is missing")
    args = ap.parse_args()

    script = SCRIPT.format(bins=" ".join(BINARIES), mods=" ".join(MODULES))
    # Send bytes: text=True would translate \n to \r\n on Windows and bash
    # would choke on "do\r".
    proc = subprocess.run(
        ["docker", "run", "--rm", "-i", args.image, "bash", "-s"],
        input=script.encode("utf-8"),
        capture_output=True,
    )
    proc = subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        proc.stdout.decode("utf-8", "replace"),
        proc.stderr.decode("utf-8", "replace"),
    )
    if proc.returncode != 0:
        print(proc.stderr.strip()[-1200:], file=sys.stderr)
        return 2

    ok: list[str] = []
    missing: list[str] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[0] not in {"BIN", "PY"}:
            continue
        kind, state, name = parts
        label = name if kind == "BIN" else f"py:{name}"
        (ok if state == "OK" else missing).append(label)

    if not args.quiet:
        print(f"image {args.image}: {len(ok)} ok / {len(missing)} missing")
        print("present:", ", ".join(ok))

    if missing:
        print("missing:", ", ".join(missing))

    hard_missing = [m for m in missing if m in REQUIRED]
    if hard_missing:
        print(f"FAILED - required tools missing: {', '.join(hard_missing)}")
        return 1
    print("ALL SANDBOX-TOOL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
