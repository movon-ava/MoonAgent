"""Docker sandbox for CTF challenge solving — native async via aiodocker."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import aiodocker

logger = logging.getLogger(__name__)

CONTAINER_LABEL = "ctf-agent"

# Containers started by a live ctf-solve process. Orphan cleanup must never
# touch these: deleting another run's container makes every tool call in that
# run fail with 404 and forces a full package reinstall in the sandbox.
_LIVE_REGISTRY = Path("logs") / "live-sandboxes.json"
_REGISTRY_TTL_S = 12 * 3600.0
_registry_lock = asyncio.Lock()

# Concurrency control
_start_semaphore: asyncio.Semaphore | None = None
_active_count: int = 0
_count_lock = asyncio.Lock()

_WARN_THRESHOLDS = {100, 200, 500}


def _read_registry() -> dict[str, dict[str, float]]:
    try:
        data = json.loads(_LIVE_REGISTRY.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        return {}


def _write_registry(data: dict[str, dict[str, float]]) -> None:
    try:
        _LIVE_REGISTRY.parent.mkdir(parents=True, exist_ok=True)
        tmp = _LIVE_REGISTRY.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(_LIVE_REGISTRY)
    except Exception as e:
        logger.debug("Could not update live sandbox registry: %s", e)


_LOCK_FILE = Path("logs") / "live-sandboxes.lock"
_LOCK_STALE_S = 30.0


@contextlib.contextmanager
def _registry_guard(timeout: float = 8.0):
    """Cross-process lock for the registry read-modify-write.

    Without it, N runs starting at the same second overwrite each other's
    entries and the next ``cleanup_orphan_containers`` deletes live sandboxes
    ("Sandbox container is gone"), forcing a full reinstall in that run.
    """
    try:
        _LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        yield
        return
    deadline = time.time() + timeout
    fd: int | None = None
    while fd is None:
        try:
            fd = os.open(_LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.time() > deadline:
                logger.debug("registry lock is stale, taking it over")
                try:
                    if time.time() - _LOCK_FILE.stat().st_mtime > _LOCK_STALE_S:
                        _LOCK_FILE.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                break
            time.sleep(0.02)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
            try:
                _LOCK_FILE.unlink()
            except OSError:
                pass


def _register_container(container_id: str) -> None:
    with _registry_guard():
        data = _read_registry()
        data[container_id] = {"started": time.time(), "pid": float(os.getpid())}
        _write_registry(data)


def _unregister_container(container_id: str) -> None:
    with _registry_guard():
        data = _read_registry()
        if container_id in data:
            data.pop(container_id, None)
            _write_registry(data)


def _pid_alive(pid: float) -> bool:
    """True when this OS process still exists.

    A hard-killed run (task manager, ``job_kill``, a crashed parent) leaves its
    container behind in the registry with its pid still recorded.  Without this
    check the entry protects that container for the whole 12-hour TTL, so the
    next batch starts a *second* sandbox and ``docker ps`` shows two.
    """
    try:
        value = int(pid)
    except (TypeError, ValueError):
        return False
    if value <= 0:
        return False
    if sys.platform == "win32":
        # os.kill(pid, 0) raises on Windows for a running process too, so ask
        # the process list instead.
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {value}", "/NH"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:  # noqa: BLE001 - best effort; assume alive on error
            return True
        return str(value) in (out.stdout or "")
    try:
        os.kill(value, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _live_container_ids() -> set[str]:
    """Container ids started by a run that is still alive (and not too old)."""
    now = time.time()
    data = _read_registry()
    live: set[str] = set()
    changed = False
    for cid, meta in list(data.items()):
        started = float(meta.get("started", 0) or 0)
        if now - started > _REGISTRY_TTL_S:
            data.pop(cid, None)
            changed = True
            continue
        pid = float(meta.get("pid", 0) or 0)
        if pid and not _pid_alive(pid):
            # The run that owned this container is gone; nothing will ever
            # unregister it, so drop it here and let cleanup reclaim the box.
            data.pop(cid, None)
            changed = True
            continue
        live.add(cid)
    if changed:
        _write_registry(data)
    return live


def configure_semaphore(max_concurrent: int = 50) -> None:
    """Set the max concurrent container starts. Call once at startup."""
    global _start_semaphore
    _start_semaphore = asyncio.Semaphore(max_concurrent)


async def _track_start() -> None:
    global _active_count
    async with _count_lock:
        _active_count += 1
        if _active_count in _WARN_THRESHOLDS:
            logger.warning("Active containers: %d", _active_count)


async def _track_stop() -> None:
    global _active_count
    async with _count_lock:
        _active_count = max(0, _active_count - 1)


_MEM_TOTAL: int | None = None


def _parse_memory_bytes(text: str) -> int:
    raw = str(text or "").strip().lower()
    if not raw:
        return 0
    units = {"k": 1024, "kb": 1024, "m": 1024**2, "mb": 1024**2, "g": 1024**3, "gb": 1024**3}
    for suffix in ("gb", "mb", "kb", "g", "m", "k"):
        if raw.endswith(suffix):
            try:
                return int(float(raw[: -len(suffix)]) * units[suffix])
            except ValueError:
                return 0
    try:
        return int(float(raw))
    except ValueError:
        return 0


def docker_memory_total() -> int:
    """Bytes of RAM available to containers (Docker Desktop's WSL2 VM)."""
    global _MEM_TOTAL
    if _MEM_TOTAL is not None:
        return _MEM_TOTAL
    try:
        out = subprocess.run(
            ["docker", "info", "--format", "{{.MemTotal}}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        _MEM_TOTAL = int(out.stdout.strip() or 0)
    except Exception:  # noqa: BLE001 - best effort; 0 means "unknown"
        _MEM_TOTAL = 0
    return _MEM_TOTAL


def memory_slots(memory_limit: str = "4g", reserve: float = 0.8) -> int:
    """How many sandboxes of ``memory_limit`` fit without OOM-killing the VM.

    Six 4 GB containers on an 8 GB WSL VM crashed ``wslservice.exe`` and every
    solver died at once, so callers should cap container concurrency with this.
    """
    total = docker_memory_total()
    per = _parse_memory_bytes(memory_limit)
    if total <= 0 or per <= 0:
        return 1
    return max(1, int((total * reserve) // per))


# Aliases used by the round runner / CLI preflight.
sandbox_memory_total = docker_memory_total
sandbox_memory_slots = memory_slots


def _makedirs_workspace() -> str:
    """Create a per-challenge workspace on the configured (large) drive.

    Extracted attachments can be several GB (memory dumps, disk images), so the
    default lives next to the project instead of on the system drive:
    ``F:\\ctf_agent\\workspaces``. Override with ``CTF_WORKSPACE_ROOT``.
    """
    root = os.environ.get("CTF_WORKSPACE_ROOT", r"F:\ctf_agent\workspaces")
    try:
        Path(root).mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix="ctf-workspace-", dir=root)
    except Exception:
        return tempfile.mkdtemp(prefix="ctf-workspace-")


async def cleanup_orphan_containers(min_age_seconds: float = 3600.0, force: bool = False) -> None:
    """Kill leftover ctf-agent containers from a previous run.

    Containers started by a live run are protected by a registry file
    (``logs/live-sandboxes.json``); only containers older than
    ``min_age_seconds`` *and* not registered are removed. Deleting another
    run's container makes every tool call in that run fail with
    ``404 No such container`` and forces a full package reinstall.

    ``force=True`` removes every container with our label, registry included.
    The dashboard uses it after killing a run: the solver processes are gone,
    so their containers can only be leftovers.
    """
    try:
        docker = aiodocker.Docker()
        try:
            containers = await docker.containers.list(
                all=True,
                filters={"label": [CONTAINER_LABEL]},
            )
            removed = 0
            live = _live_container_ids()
            for c in containers:
                try:
                    info = await c.show()
                except Exception:
                    continue
                if info.get("Id") in live and not force:
                    continue  # a running ctf-solve owns it
                age = _container_age_seconds(info.get("Created"))
                if not force and age is not None and age < min_age_seconds:
                    continue
                try:
                    await c.delete(force=True)
                    removed += 1
                except Exception:
                    logger.debug("suppressed exception in cleanup_orphan_containers", exc_info=True)
            if removed:
                logger.info("Cleaned up %d orphan container(s)", removed)
        finally:
            await docker.close()
    except Exception as e:
        logger.warning("Orphan cleanup failed: %s", e)


def _is_path_missing(exc: Exception) -> bool:
    """True when Docker's 404 is about a path inside a live container.

    Both a deleted container and a missing file answer with HTTP 404. The
    latter says ``Could not find the file ... in container <id>``; treating it
    as "container gone" recreates a healthy container on every read of a wrong
    path (and leaks the old one) — that is what happened during the parallel
    11-07 batch, where MISC2 rebuilt its container five times in a minute.
    """
    message = str(getattr(exc, "message", "") or exc).lower()
    return "could not find the file" in message or "no such file" in message


def _is_missing_container(exc: Exception) -> bool:
    """True when a Docker error means the container no longer exists."""
    status = getattr(exc, "status", None)
    message = str(getattr(exc, "message", "") or exc)
    if _is_path_missing(exc):
        return False
    return status == 404 or "No such container" in message or "404 Not Found" in message


def _container_age_seconds(created: str | None) -> float | None:
    """Age of a Docker ``Created`` timestamp in seconds (None if unparsable)."""
    if not created:
        return None
    text = created.strip()
    # Docker emits nanosecond precision; fromisoformat accepts microseconds only.
    text = re.sub(r"\.(\d{6})\d+", r".\1", text)
    try:
        return time.time() - datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str


VPN_IMAGE_ENV = "CTF_SANDBOX_VPN_IMAGE"
VPN_CONFIG_ENV = "CTF_OPENVPN_CONFIG"
VPN_ROUTES_ENV = "CTF_VPN_ROUTES"
VPN_HEALTH_ENV = "CTF_VPN_HEALTH_URL"
DEFAULT_VPN_ROUTES = "10.0.0.0/8"
DEFAULT_VPN_MTU = "1300"
VPN_MTU_ENV = "CTF_VPN_MTU"
# Join an existing docker network (a benchmark's compose project) so `target`
# resolves the same way it does for the evaluator, instead of relying on
# published host ports.
NETWORK_ENV = "CTF_SANDBOX_NETWORK"
#: Lock the container's egress to the challenge target (see backend/egress.py).
#: "0" turns it off for a challenge that legitimately needs the open internet.
EGRESS_ENV = "CTF_SANDBOX_EGRESS"
_VPN_UNSUPPORTED_OPTIONS = ("compat-mode", "ignore-unknown-option")


def _egress_lock_enabled() -> bool:
    """True unless CTF_SANDBOX_EGRESS is explicitly off.

    Default is on: a training run should be able to reach its target and nothing
    else. Set ``CTF_SANDBOX_EGRESS=0`` for a challenge that genuinely needs the
    open internet (a package mirror, a third-party API in its chain).
    """
    raw = (os.environ.get(EGRESS_ENV, "").strip().strip('"') or "").lower()
    return raw not in {"0", "off", "false", "no"}


def _sanitize_vpn_profile(source: str) -> str:
    """Return a profile path openvpn 2.5 can parse.

    The platform ships profiles with ``compat-mode 2.4.8`` (an OpenVPN 2.6
    option) plus an ``ignore-unknown-option`` guard. Ubuntu 22.04's 2.5.x knows
    the option name but rejects the value, so the guard does not help and the
    tunnel never starts. A throwaway copy without those lines parses fine; on
    2.5 the defaults already match what ``compat-mode 2.4.8`` asks for.
    """
    text = Path(source).read_text(encoding="utf-8", errors="replace")
    keep = [
        line
        for line in text.splitlines()
        if not line.strip().lower().startswith(_VPN_UNSUPPORTED_OPTIONS)
    ]
    cleaned = "\n".join(keep) + "\n"
    if cleaned == text:
        return source
    target = Path(tempfile.gettempdir()) / f"ctf-vpn-{os.getpid()}-{Path(source).stem}.ovpn"
    target.write_text(cleaned, encoding="utf-8")
    return str(target)


def _vpn_config_path() -> str:
    """Host path of the OpenVPN profile, or "" when the tunnel is not wanted."""
    raw = os.environ.get(VPN_CONFIG_ENV, "").strip().strip('"')
    if not raw:
        return ""
    path = Path(raw).expanduser()
    if not path.is_file():
        logger.warning("%s points at a missing file: %s", VPN_CONFIG_ENV, raw)
        return ""
    return str(path.resolve())


def configure_vpn_from_settings(settings: Any) -> None:
    """Publish the VPN settings into the environment the tools read.

    ``.env`` is loaded into ``Settings``, not into ``os.environ``. The sandbox and
    the target probe read plain environment variables (they are constructed deep
    in worker code with no settings handle), so the one place that *does* have
    settings copies them across. Explicit environment variables win.
    """
    pairs = (
        (VPN_CONFIG_ENV, getattr(settings, "ctf_openvpn_config", "")),
        (VPN_ROUTES_ENV, getattr(settings, "ctf_vpn_routes", "")),
        (VPN_HEALTH_ENV, getattr(settings, "ctf_vpn_health_url", "")),
        (VPN_IMAGE_ENV, getattr(settings, "ctf_sandbox_vpn_image", "")),
    )
    for name, value in pairs:
        text = str(value or "").strip().strip('"')
        if text and not os.environ.get(name, "").strip():
            os.environ[name] = text


@dataclass
class DockerSandbox:
    """Isolated Docker container for a single solver agent."""

    image: str
    challenge_dir: str
    memory_limit: str = "4g"
    cpu_limit: float = 0.0
    workspace_dir: str = ""
    vpn_config: str = ""
    #: Hosts the run is allowed to reach once the egress lock is installed.
    egress_hosts: tuple[str, ...] = ()
    _container: Any = field(default=None, repr=False)
    _docker: Any = field(default=None, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _last_gone: str = field(default="", repr=False)

    @property
    def container_id(self) -> str:
        """The Docker container ID, available after start()."""
        if not self._container:
            raise RuntimeError("Sandbox not started")
        return self._container.id

    def _parse_memory_limit(self) -> int:
        s = self.memory_limit.strip().lower()
        try:
            if s.endswith("g"):
                return int(s[:-1]) * 1024 * 1024 * 1024
            if s.endswith("m"):
                return int(s[:-1]) * 1024 * 1024
            return int(s)
        except (ValueError, IndexError):
            logger.warning("Invalid memory_limit %r, defaulting to 4GB", self.memory_limit)
            return 4 * 1024 * 1024 * 1024

    async def start(self) -> None:
        sem = _start_semaphore or asyncio.Semaphore(50)
        async with sem:
            self._docker = aiodocker.Docker()
            pinned = os.environ.get("CTF_WORKSPACE_DIR", "").strip()
            self.workspace_dir = pinned or _makedirs_workspace()
            await self._start_container()

    async def _start_container(self) -> None:
        """Create and start the challenge container (also used for recovery)."""
        if self._docker is None:
            raise RuntimeError("Sandbox not started")
        if not self.workspace_dir:
            pinned = os.environ.get("CTF_WORKSPACE_DIR", "").strip()
            self.workspace_dir = pinned or _makedirs_workspace()

        challenge_root = Path(self.challenge_dir).resolve()
        distfiles = str(challenge_root / "distfiles")
        meta_yml = str(challenge_root / "metadata.yml")

        binds: list[str] = [f"{self.workspace_dir}:/challenge/workspace:rw"]
        if Path(distfiles).exists():
            binds.append(f"{distfiles}:/challenge/distfiles:ro")
        if Path(meta_yml).exists():
            binds.append(f"{meta_yml}:/challenge/metadata.yml:ro")

        image = self.image
        vpn = self.vpn_config or _vpn_config_path()
        if vpn:
            # The tunnel has to live inside the container: connecting the
            # Windows host would need an admin TAP driver, and the solver
            # shell is what actually talks to the target network.
            binds.append(f"{_sanitize_vpn_profile(vpn)}:/challenge/.vpn/config.ovpn:ro")
            image = (
                os.environ.get(VPN_IMAGE_ENV, "").strip().strip('"') or "ctf-sandbox-vpn:latest"
            )

        host_config: dict[str, Any] = {
            "Binds": binds,
            "ExtraHosts": ["host.docker.internal:host-gateway"],
            "CapAdd": ["SYS_ADMIN", "SYS_PTRACE"],
            "SecurityOpt": ["seccomp=unconfined"],
            "Memory": self._parse_memory_limit(),
        }
        # 0 means "no cap": Docker then gives the container all host cores.
        # A hard 2-CPU cap made brute-force jobs (partial-key search, keygen)
        # crawl and get SIGKILLed by the wait-timeout, so it is opt-in now.
        if self.cpu_limit and self.cpu_limit > 0:
            host_config["NanoCpus"] = int(self.cpu_limit * 1e9)

        # Docker Desktop's WSL2 VM has no /dev/loop-control, and mapping a
        # device that does not exist makes container creation fail. Only map
        # it when the host really exposes it (native Linux with loop module).
        devices: list[dict[str, Any]] = []
        loop_device = "/dev/loop-control"
        if Path(loop_device).exists():
            devices.append(
                {
                    "PathOnHost": loop_device,
                    "PathInContainer": loop_device,
                    "CgroupPermissions": "rwm",
                }
            )
        if vpn:
            # NET_ADMIN to create tun0 + routes; /dev/net/tun is what openvpn
            # opens. Capabilities are enough — privileged mode is not needed.
            host_config["CapAdd"] = [*host_config["CapAdd"], "NET_ADMIN"]
            devices.append(
                {
                    "PathOnHost": "/dev/net/tun",
                    "PathInContainer": "/dev/net/tun",
                    "CgroupPermissions": "rwm",
                }
            )
        elif _egress_lock_enabled():
            # iptables needs NET_ADMIN even though nothing else here does.
            host_config["CapAdd"] = [*host_config["CapAdd"], "NET_ADMIN"]
        if devices:
            host_config["Devices"] = devices

        config = {
            "Image": image,
            "Cmd": ["sleep", "infinity"],
            "WorkingDir": "/challenge",
            "Tty": False,
            "Labels": {CONTAINER_LABEL: "true"},
            "HostConfig": host_config,
        }

        network = (os.environ.get(NETWORK_ENV, "").strip() or "").strip('"')
        if network:
            config["NetworkingConfig"] = {"EndpointsConfig": {network: {}}}

        self._container = await self._docker.containers.create(config)
        await self._container.start()
        await _track_start()
        _register_container(self._container.id)

        info = await self._container.show()
        short_id = info["Id"][:12]
        logger.info("Sandbox started: %s", short_id)

        if vpn:
            await self._start_vpn()
        elif _egress_lock_enabled():
            await self._lock_egress()

    async def _start_vpn(self) -> None:
        """Bring up the OpenVPN tunnel inside the container and prove it works.

        openvpn's own route push often fails inside Docker (the pushed
        gateway is unreachable at that moment), so the routes are installed
        afterwards instead of trusting the server push.
        """
        routes = (os.environ.get(VPN_ROUTES_ENV, "").strip() or DEFAULT_VPN_ROUTES).split()
        health = os.environ.get(VPN_HEALTH_ENV, "").strip()
        mtu = (os.environ.get(VPN_MTU_ENV, "").strip() or DEFAULT_VPN_MTU)
        script = [
            "mkdir -p /challenge/.vpn",
            # Match the binary name only: `pkill -f openvpn` would match (and
            # kill) this very `bash -c` wrapper, whose command line contains it.
            "pkill -x openvpn 2>/dev/null || true",
            "openvpn --config /challenge/.vpn/config.ovpn --daemon"
            " --log /challenge/.vpn/openvpn.log --writepid /challenge/.vpn/openvpn.pid",
            "i=0; while [ $i -lt 60 ]; do"
            " ip -o addr show tun0 >/dev/null 2>&1 && break;"
            " i=$((i+1)); sleep 0.5; done",
            "ip -o addr show tun0 >/dev/null 2>&1 || { echo VPN_NO_TUN0; tail -5 /challenge/.vpn/openvpn.log; exit 1; }",
        ]
        # A 1500-byte tun MTU inside Docker silently drops the packets that
        # carry a TLS ClientHello: the TCP connect succeeds, then every request
        # hangs. 1300 leaves room for the UDP encapsulation.
        if mtu:
            script.append(f"ip link set tun0 mtu {shlex.quote(mtu)}")
        for route in routes:
            script.append(f"ip route replace {shlex.quote(route)} dev tun0")
        script.append("ip -o addr show tun0 | head -1")
        if health:
            script.append(
                f"curl -s -m 8 -o /dev/null -w 'VPN_HEALTH=%{{http_code}}' {shlex.quote(health)} || true"
            )
        res = await self.exec("\n".join(script), timeout_s=120)
        out = f"{res.stdout}\n{res.stderr}".strip()
        if res.exit_code != 0:
            logger.error("VPN bootstrap failed: %s", out[-400:])
            raise RuntimeError(f"VPN bootstrap failed: {out[-400:]}")
        logger.info("VPN up: %s", out[-200:])

    async def _lock_egress(self) -> None:
        """Install the egress rules from :mod:`backend.egress` inside the container.

        ``WEB_FETCH_ENABLED=0`` only removes a tool; the shell can still ``curl``
        a writeup.  This closes that door for every process in the container.
        The lock is verified rather than assumed: if ``iptables`` cannot install
        the REJECT rule the run is logged loudly, because a silently absent lock
        is worse than a known-open one.
        """
        from backend import egress

        ips = egress.resolve(self.egress_hosts)
        allow_private = any(egress.is_private(ip) for ip in ips)
        if not self.egress_hosts:
            logger.info("Egress lock: no target hosts to allow (DNS only; no private ranges)")
        elif not allow_private:
            logger.info("Egress lock: public target; private ranges blocked")
        res = await self.exec(
            egress.script(ips, allow_private=allow_private), timeout_s=60
        )
        out = f"{res.stdout}\n{res.stderr}".strip()
        if res.exit_code != 0:
            logger.error("Egress lock FAILED (run stays open): %s", out[-400:])
            return
        logger.info(
            "Egress lock on: allowed %s%s; everything else rejected",
            ", ".join(ips) or "(no resolved target)",
            " + private ranges" if allow_private else "",
        )

    def _death_reason(self) -> str:
        return self._last_gone or "no docker error recorded"
    def _note_gone(self, exc: Exception) -> None:
        """Record why the container vanished so the warning is actionable."""
        if _is_missing_container(exc):
            self._last_gone = f"{type(exc).__name__}: {str(getattr(exc, 'message', '') or exc)[:160]}"

    async def _recover_container(self) -> bool:
        """Recreate the container after it disappeared (docker rm, engine reset).

        The workspace/distfiles binds are still on the host, so a fresh
        container sees the same files again. Without this the solver keeps
        retrying against a dead container id and burns its whole step budget.
        """
        logger.warning("Sandbox container is gone — recreating it (%s)", self._death_reason())
        try:
            if self._container is not None:
                _unregister_container(self._container.id)
                # Best effort: a half-dead container still holds ~4GB of the
                # shared Docker VM. Parallel runs used to leak one per retry.
                await self._container.delete(force=True)
        except Exception:
            logger.debug("suppressed exception in _recover_container", exc_info=True)
        try:
            await _track_stop()  # the dead container is still counted as active
        except Exception:
            logger.debug("suppressed exception in _recover_container", exc_info=True)
        try:
            await self._start_container()
            return True
        except Exception as e:
            logger.error("Sandbox recovery failed: %s", e)
            return False

    async def exec(self, command: str, timeout_s: int = 300) -> ExecResult:
        if not self._container:
            raise RuntimeError("Sandbox not started")

        async with self._lock:
            try:
                return await self._exec_inner(command, timeout_s)
            except aiodocker.exceptions.DockerError as e:
                # Container was deleted (e.g., sibling solver found the flag,
                # or docker rm from another process). Recreate it once and
                # retry so the solver does not spin on a dead container id.
                self._note_gone(e)
                if _is_missing_container(e) and await self._recover_container():
                    try:
                        return await self._exec_inner(command, timeout_s)
                    except aiodocker.exceptions.DockerError as retry_error:
                        return ExecResult(
                            exit_code=-1, stdout="", stderr=f"Container gone: {retry_error}"
                        )
                return ExecResult(exit_code=-1, stdout="", stderr=f"Container gone: {e}")

    async def _exec_inner(self, command: str, timeout_s: int) -> ExecResult:
        # Wrap command with `timeout` so the container kills the process on expiry.
        # --signal=KILL ensures hard kill; --kill-after=5 is a safety net.
        wrapped = f"timeout --signal=KILL --kill-after=5 {timeout_s} bash -c {shlex.quote(command)}"
        exec_instance = await self._container.exec(
            cmd=["bash", "-c", wrapped],
            stdout=True,
            stderr=True,
            tty=False,
        )

        stream = exec_instance.start(detach=False)
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []

        async def _collect() -> None:
            while True:
                msg = await stream.read_out()
                if msg is None:
                    break
                if msg.stream == 1:
                    stdout_chunks.append(msg.data)
                else:
                    stderr_chunks.append(msg.data)

        try:
            # Give extra margin beyond the container-side timeout
            await asyncio.wait_for(_collect(), timeout=timeout_s + 30)
        except TimeoutError:
            try:
                await stream.close()
            except Exception:
                logger.debug("suppressed exception in _collect", exc_info=True)
            return ExecResult(
                exit_code=-1,
                stdout=b"".join(stdout_chunks).decode("utf-8", errors="replace"),
                stderr="Command timed out",
            )

        inspect = await exec_instance.inspect()
        exit_code = inspect.get("ExitCode", 0)

        return ExecResult(
            exit_code=exit_code,
            stdout=b"".join(stdout_chunks).decode("utf-8", errors="replace"),
            stderr=b"".join(stderr_chunks).decode("utf-8", errors="replace"),
        )

    async def read_file(self, path: str) -> str | bytes:
        """Read a file from the container. Returns str for text, bytes for binary."""
        if not self._container:
            raise RuntimeError("Sandbox not started")

        try:
            tar = await asyncio.wait_for(
                self._container.get_archive(path),
                timeout=30,
            )
        except aiodocker.exceptions.DockerError as e:
            if _is_path_missing(e):
                # The container is alive; the caller asked for a path that
                # does not exist. Report it instead of rebuilding the sandbox.
                raise FileNotFoundError(f"No file found at {path}") from e
            self._note_gone(e)
            if not (_is_missing_container(e) and await self._recover_container()):
                raise
            tar = await asyncio.wait_for(
                self._container.get_archive(path),
                timeout=30,
            )
        except TimeoutError as e:
            raise TimeoutError(f"Timed out reading {path}") from e

        # aiodocker 0.26.0 returns tarfile.TarFile directly
        with tar:
            for member in tar:
                if member.isfile():
                    f = tar.extractfile(member)
                    if f:
                        data = f.read()
                        try:
                            return data.decode("utf-8")
                        except UnicodeDecodeError:
                            return data
        raise FileNotFoundError(f"No file found at {path}")

    async def read_file_bytes(self, path: str) -> bytes:
        """Read a file from the container as raw bytes."""
        result = await self.read_file(path)
        if isinstance(result, str):
            return result.encode("utf-8")
        return result

    async def write_file(self, path: str, content: str | bytes) -> None:
        """Write a file into the container via tar archive."""
        if not self._container:
            raise RuntimeError("Sandbox not started")

        if isinstance(content, str):
            content = content.encode("utf-8")

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name=path.rsplit("/", 1)[-1])
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
        buf.seek(0)

        # Docker paths are POSIX; str(Path(...)) on Windows would send
        # "\challenge\workspace" and the engine answers 404 "Could not find
        # the file".
        parent = path.rsplit("/", 1)[0] or "/"

        try:
            await asyncio.wait_for(
                self._container.put_archive(parent, buf.getvalue()),
                timeout=30,
            )
        except aiodocker.exceptions.DockerError as e:
            if _is_path_missing(e):
                raise FileNotFoundError(f"Cannot write {path}: parent directory is missing") from e
            self._note_gone(e)
            if not (_is_missing_container(e) and await self._recover_container()):
                raise
            await asyncio.wait_for(
                self._container.put_archive(parent, buf.getvalue()),
                timeout=30,
            )
        except TimeoutError as e:
            raise TimeoutError(f"Timed out writing {path}") from e

    async def copy_from(self, container_path: str, host_path: str) -> None:
        """Copy a file from the container to the host."""
        data = await self.read_file_bytes(container_path)
        Path(host_path).parent.mkdir(parents=True, exist_ok=True)
        Path(host_path).write_bytes(data)

    async def stop(self) -> None:
        if self._container:
            try:
                _unregister_container(self._container.id)
            except Exception:
                logger.debug("suppressed exception in stop", exc_info=True)
            try:
                await self._container.delete(force=True)
            except Exception:
                logger.debug("suppressed exception in stop", exc_info=True)
            self._container = None
            await _track_stop()

        if self._docker:
            try:
                await self._docker.close()
            except Exception:
                logger.debug("suppressed exception in stop", exc_info=True)
            self._docker = None

        if self.workspace_dir:
            import shutil
            try:
                shutil.rmtree(self.workspace_dir, ignore_errors=True)
            except Exception:
                logger.debug("suppressed exception in stop", exc_info=True)
            self.workspace_dir = ""
        logger.info("Sandbox stopped")
