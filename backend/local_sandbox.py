"""A sandbox that is just the current container.

The hosted evaluation runs our agent *inside* the platform's sandbox: there is
no Docker daemon to talk to, so :class:`backend.sandbox.DockerSandbox` cannot
work.  This adapter implements the same duck-typed interface the solver and the
tools rely on (``start``/``stop``/``exec``/``read_file``/``write_file``/
``workspace_dir``/``container_id``/``own_addrs``) by running commands in a
plain subprocess.

Paths: the agent believes its workspace is ``/challenge/workspace``.  We map the
virtual root (``/challenge`` by default) onto a real directory so every tool's
absolute path keeps working without changing the tools.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

from backend.sandbox import ExecResult

DEFAULT_ROOT = "/challenge"


class LocalSandbox:
    """Run commands in the current process tree instead of a container."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        *,
        virtual_root: str = DEFAULT_ROOT,
        workdir: str = "",
    ) -> None:
        self.virtual_root = virtual_root.rstrip("/") or DEFAULT_ROOT
        self.base_dir = Path(base_dir or os.environ.get("CTF_LOCAL_ROOT") or tempfile.mkdtemp(prefix="ctf-local-"))
        self.workspace_dir = Path(workdir or os.environ.get("CTF_LOCAL_WORKSPACE") or (self.base_dir / "workspace"))
        self.container_id = "local"
        self.own_addrs: list[str] = []
        self._container = None  # solver checks this to decide whether to start
        self._tool_output_dir_ready = False
        self._started = False

    # ---------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        for sub in ("workspace", "distfiles"):
            (self.base_dir / sub).mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._container = {"id": "local"}
        self._started = True

    async def stop(self) -> None:
        self._container = None
        self._started = False

    # ------------------------------------------------------------------ mapping
    def _map(self, path: str) -> str:
        text = str(path)
        if text == self.virtual_root:
            return str(self.base_dir)
        if text.startswith(self.virtual_root + "/"):
            return str(self.base_dir) + text[len(self.virtual_root):]
        return text

    def _map_command(self, command: str) -> str:
        if self.virtual_root in command:
            return command.replace(self.virtual_root, str(self.base_dir))
        return command

    # -------------------------------------------------------------------- exec
    async def exec(self, command: str, timeout_s: int = 300, env: dict | None = None) -> ExecResult:
        real = self._map_command(command)
        merged = {**os.environ, "CTF_SANDBOX": "local", "HOME": os.environ.get("HOME", "/tmp")}
        if env:
            merged.update(env)
        proc = await asyncio.create_subprocess_shell(
            real,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.base_dir),
            env=merged,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
            return ExecResult(
                exit_code=proc.returncode or 0,
                stdout=out.decode("utf-8", "replace"),
                stderr=err.decode("utf-8", "replace"),
            )
        except TimeoutError:
            with_suppress = getattr(proc, "kill", None)
            if with_suppress:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            return ExecResult(exit_code=124, stdout="", stderr=f"timeout after {timeout_s}s")

    # -------------------------------------------------------------------- files
    async def write_file(self, path: str, content: str | bytes) -> None:
        target = Path(self._map(path))
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")

    async def read_file(self, path: str) -> str:
        return Path(self._map(path)).read_text(encoding="utf-8", errors="replace")

    async def read_file_bytes(self, path: str) -> bytes:
        return Path(self._map(path)).read_bytes()

    async def copy_from(self, path: str, dest: str | Path) -> None:
        shutil.copy2(self._map(path), Path(dest))

    # ------------------------------------------------------------------- nicety
    def describe(self) -> str:
        return f"local sandbox root={self.base_dir} workspace={self.workspace_dir}"
