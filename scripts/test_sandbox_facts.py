"""Probe the built sandbox image for the tool facts the prompts publish.

The counterpart of ``scripts/test_tool_facts.py``: that file checks the repo
text, this one checks what a run actually reads.  ``sandbox/Dockerfile.sandbox``
``COPY``s ``sandbox/sandbox-tools.txt`` into ``/tools.txt``, so editing the
source only takes effect after a rebuild — that gap is exactly what shipped a
six-day-old ``/tools.txt`` claiming ARM64 while the workspace said x86_64.
On the stale 2026-11-12 image this script fails the freshness and ARM64 checks.

Needs Docker.  Without it the script prints SKIP and exits 0 so it can sit in a
commit gate; run it by hand (or in CI with Docker) after every image rebuild.
Everything image-side goes through a single ``docker run`` to keep it fast.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone

IMAGE = "ctf-sandbox:latest"
# The build this check exists because of.  Any image built from now on passes.
MIN_BUILD = datetime(2026, 11, 19, tzinfo=timezone.utc)
STALE_IMAGE_ID = "d572fb35e66d"

# One run, labelled lines parsed below.  ``pdg`` on /bin/ls is the probe the
# skill tells the solver to use: with no r2ghidra it prints the
# ``r2pm -ci r2ghidra`` hint.  r2's exit code is not a stable verdict here (it
# has been observed as both 0 and 1), so the hint text is what the check uses.
PROBE = r"""
echo "ARM64_COUNT=$(grep -c ARM64 /tools.txt || true)"
echo "PYGHIDRA_COUNT=$(grep -c pyghidra /tools.txt || true)"
echo "X86_COUNT=$(grep -c x86_64 /tools.txt || true)"
echo "GHIDRA_PATHS=$(find / -maxdepth 3 -iname '*ghidra*' 2>/dev/null | wc -l)"
echo "PDG_HINT=$(r2 -q -c pdg /bin/ls 2>&1 | grep -c 'r2pm -ci r2ghidra' || true)"
r2 -q -c pdg /bin/ls >/dev/null 2>&1
echo "PDG_RC=$?"
python3 -c 'import pyghidra' >/dev/null 2>&1
echo "PYIMPORT_RC=$?"
python3 -c 'import os; print("GHIDRA_ENV=" + (os.environ.get("GHIDRA_INSTALL_DIR") or "unset"))'
"""

CHECKS = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILURES.append(name)


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )


def image_meta() -> tuple[str, str] | None:
    proc = _docker("image", "inspect", IMAGE, "--format", "{{.Id}}|{{.Created}}")
    if proc.returncode != 0:
        return None
    image_id, _, created = (proc.stdout or "").strip().partition("|")
    return image_id, created


def probe() -> dict[str, str] | None:
    proc = _docker("run", "--rm", "--entrypoint", "sh", IMAGE, "-c", PROBE)
    if proc.returncode != 0:
        print((proc.stdout or "") + (proc.stderr or ""))
        return None
    values: dict[str, str] = {}
    for line in (proc.stdout or "").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    return values


def main() -> int:
    meta = image_meta()
    if meta is None:
        print(f"SKIP: Docker or image {IMAGE} not available")
        return 0
    image_id, created = meta
    print(f"probing {IMAGE} ({image_id[:19]}, {created})")

    try:
        built = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        built = None
    check(
        "the image was rebuilt after the tool-fact fixes",
        built is not None and built >= MIN_BUILD,
        f"created={created}",
    )
    check("the image id is not the stale one", not image_id.startswith("sha256:" + STALE_IMAGE_ID), image_id[:19])

    values = probe()
    if values is None:
        check("the probe run succeeds", False)
        print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
        return 1

    check("/tools.txt no longer claims ARM64", values.get("ARM64_COUNT") == "0", values.get("ARM64_COUNT", "?"))
    check(
        "/tools.txt still mentions the pyghidra wrapper",
        values.get("PYGHIDRA_COUNT", "0").isdigit() and int(values["PYGHIDRA_COUNT"]) >= 1,
        values.get("PYGHIDRA_COUNT", "?"),
    )
    check(
        "/tools.txt says x86_64",
        values.get("X86_COUNT", "0").isdigit() and int(values["X86_COUNT"]) >= 1,
        values.get("X86_COUNT", "?"),
    )
    check("no Ghidra core on the image", values.get("GHIDRA_PATHS") == "0", values.get("GHIDRA_PATHS", "?"))
    check(
        "the r2ghidra probe yields exactly one hint line",
        values.get("PDG_HINT") == "1",
        values.get("PDG_HINT", "?"),
    )
    check("python3 still imports pyghidra", values.get("PYIMPORT_RC") == "0", values.get("PYIMPORT_RC", "?"))
    check(
        "GHIDRA_INSTALL_DIR is unset inside the image",
        values.get("GHIDRA_ENV") == "unset",
        values.get("GHIDRA_ENV", "?"),
    )

    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
