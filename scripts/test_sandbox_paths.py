"""Classify Docker 404s: a missing file must not look like a dead container.

Regression for the 11-07 parallel batch: MISC2 asked for files that did not
exist yet, every 404 rebuilt the sandbox, and the old containers leaked.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import aiodocker.exceptions  # noqa: E402

from backend.sandbox import _is_missing_container, _is_path_missing  # noqa: E402


def _err(status: int, message: str) -> aiodocker.exceptions.DockerError:
    return aiodocker.exceptions.DockerError(status, message)


def main() -> None:
    checks = 0

    missing_file = _err(
        404,
        "Could not find the file /challenge/workspace/echo.png in container "
        "13fe471c8f143373f511495d54549cad1a3a9e8ef81d0969f394ef7a031a9df7",
    )
    assert _is_path_missing(missing_file), "missing file must be classified as a path problem"
    assert not _is_missing_container(missing_file), "missing file must NOT mean a dead container"
    checks += 2

    dead = _err(404, "No such container: 13fe471c8f14")
    assert _is_missing_container(dead), "deleted container must be recognised"
    assert not _is_path_missing(dead), "missing container is not a path problem"
    checks += 2

    gone_plain = _err(404, "404 Not Found")
    assert _is_missing_container(gone_plain), "bare 404 still means the container is gone"
    checks += 1

    other = _err(500, "server error")
    assert not _is_missing_container(other) and not _is_path_missing(other)
    checks += 1

    # The recovery path must delete the dead container before creating a new one.
    source = (ROOT / "backend" / "sandbox.py").read_text(encoding="utf-8")
    assert "await self._container.delete(force=True)" in source, "recovery must remove the old container"
    assert "_note_gone(" in source, "all recovery sites must record the reason"
    checks += 2

    checks += _check_registry_drops_dead_owner()

    print(f"missing-file ok / dead-container ok / recovery ok / registry ok ({checks} checks)")
    print("ALL SANDBOX-PATH CHECKS PASSED")


def _check_registry_drops_dead_owner() -> int:
    """A container whose owning process died must stop being protected.

    On 2026-11-19 the batch was killed at 10:55 and its container (
    ``quizzical_sammet``) was still ``Up`` an hour later: the registry entry
    carried pid 38248, that process no longer existed, and nothing ever read
    the field.  Cleanup skipped the container both because it was registered
    and because it was younger than an hour, so the next batch would have
    started a second sandbox next to it.
    """
    import json
    import os
    import tempfile
    import time
    from pathlib import Path as _Path

    import backend.sandbox as sandbox

    real = sandbox._LIVE_REGISTRY
    checks = 0
    with tempfile.TemporaryDirectory() as tmp:
        registry = _Path(tmp) / "live-sandboxes.json"
        sandbox._LIVE_REGISTRY = registry
        try:
            now = time.time()
            registry.write_text(
                json.dumps(
                    {
                        "dead": {"started": now - 60, "pid": 999_999_999},
                        "alive": {"started": now - 60, "pid": os.getpid()},
                        "expired": {"started": now - sandbox._REGISTRY_TTL_S - 5, "pid": os.getpid()},
                    }
                ),
                encoding="utf-8",
            )
            live = sandbox._live_container_ids()
            assert live == {"alive"}, f"only the live owner may stay protected, got {live}"
            checks += 1
            kept = json.loads(registry.read_text(encoding="utf-8"))
            assert set(kept) == {"alive"}, f"dead and expired entries must be pruned, got {kept}"
            checks += 1
            assert "pid" in (ROOT / "backend" / "sandbox.py").read_text(encoding="utf-8"), (
                "the registry must keep recording the owner pid"
            )
            checks += 1
        finally:
            sandbox._LIVE_REGISTRY = real
    return checks


if __name__ == "__main__":
    main()
