"""Target reachability for challenges that expose a service.

The reference agent never let a solver guess where a target lives: if the
platform's endpoint is gone the run is told to rebuild it. We keep the same
rule — before every ``bash`` the solver re-checks the target it was given, and
a dead target fails fast with an actionable message instead of letting the model
spend a hundred tool calls scanning ``host.docker.internal``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# "host:port" or the CTF+ form "host port" (nc1.ctfplus.cn 36331).
_HOST_PORT_RE = re.compile(
    r"(?P<host>(?:\d{1,3}(?:\.\d{1,3}){3})|(?:[A-Za-z0-9][A-Za-z0-9._-]*\.[A-Za-z]{2,})|localhost)"
    r"[:\s](?P<port>\d{1,5})\b"
)
_URL_RE = re.compile(r"(?:https?|tcp|nc)://(?P<host>[^:/\s]+)(?::(?P<port>\d{1,5}))?")

# Hosts that only resolve inside a container but mean "this machine" for us.
_LOOPBACK_ALIASES = {"host.docker.internal", "gateway.docker.internal", "docker.for.mac.host.internal"}

CACHE_TTL_S = 30.0
# Negative results expire fast: a container that is still booting becomes
# reachable a few seconds later, and the gate gives up after three strikes.
NEGATIVE_TTL_S = 5.0
_cache: dict[str, tuple[float, bool, str]] = {}


@dataclass(frozen=True)
class Target:
    host: str
    port: int

    def probe_host(self) -> str:
        return "127.0.0.1" if self.host.lower() in _LOOPBACK_ALIASES else self.host

    def label(self) -> str:
        return f"{self.host}:{self.port}"


def parse_targets(connection_info: str) -> list[Target]:
    """Extract every ``host:port`` mentioned in a ``connection_info`` block."""
    text = str(connection_info or "")
    found: list[Target] = []
    seen: set[tuple[str, int]] = set()
    for match in _HOST_PORT_RE.finditer(text):
        host = match.group("host")
        port = int(match.group("port"))
        if not (0 < port < 65536):
            continue
        key = (host.lower(), port)
        if key in seen:
            continue
        seen.add(key)
        found.append(Target(host, port))
    for match in _URL_RE.finditer(text):
        host, port = match.group("host"), match.group("port")
        if not port:
            continue
        key = (host.lower(), int(port))
        if key in seen:
            continue
        seen.add(key)
        found.append(Target(host, int(port)))
    return found


def _tcp_ok(target: Target, timeout: float) -> bool:
    try:
        with socket.create_connection((target.probe_host(), target.port), timeout=timeout):
            return True
    except OSError:
        return False


def check(connection_info: str, cache_key: str = "", timeout: float = 3.0) -> tuple[bool, str]:
    """Return ``(reachable, message)`` for the target behind ``connection_info``.

    No target configured (attachment-only challenge) is always "reachable" — the
    check only applies to challenges that were given a host:port.
    """
    targets = parse_targets(connection_info)
    if not targets:
        return True, ""
    key = cache_key or targets[0].label()
    now = time.time()
    cached = _cache.get(key)
    if cached and now - cached[0] < CACHE_TTL_S:
        return cached[1], cached[2]
    for target in targets:
        if _tcp_ok(target, timeout):
            _cache[key] = (now, True, "")
            return True, ""
    message = (
        f"TARGET DOWN: cannot reach {', '.join(t.label() for t in targets)}. "
        "The challenge service is gone (instance expired or was replaced) - do NOT scan ports. "
        "Ask the coordinator to rebuild the target (spawn_swarm again / ensure_env), then retry."
    )
    _cache[key] = (now, False, message)
    return False, message


def forget(cache_key: str = "") -> None:
    if cache_key:
        _cache.pop(cache_key, None)
    else:
        _cache.clear()


def _probe_script(host: str, port: int, timeout: int) -> str:
    """Shell snippet that says ``__TARGET_OK__`` only when *something* answers.

    Three independent methods (curl, bash ``/dev/tcp``, nc) because a single one
    lies: a TLS-only port refuses ``/dev/tcp`` in some images, a 404 from curl is
    still proof of life, and a missing binary looks exactly like a dead target.
    """
    template = (
        "h={host}; p={port}; t={timeout}; "
        "if command -v curl >/dev/null 2>&1; then "
        "c=$(curl -s -m $t -o /dev/null -w '%{{http_code}}' \"http://$h:$p/\" 2>/dev/null); "
        "case \"$c\" in [1-5][0-9][0-9]) echo __TARGET_OK__; exit 0;; esac; fi; "
        "if command -v bash >/dev/null 2>&1; then "
        "if command -v timeout >/dev/null 2>&1; then "
        "timeout $t bash -c \"cat < /dev/null > /dev/tcp/$h/$p\" 2>/dev/null; "
        "else bash -c \"cat < /dev/null > /dev/tcp/$h/$p\" 2>/dev/null; fi; "
        "if [ $? -eq 0 ]; then echo __TARGET_OK__; exit 0; fi; fi; "
        "if command -v nc >/dev/null 2>&1; then "
        "nc -z -w $t \"$h\" \"$p\" 2>/dev/null && {{ echo __TARGET_OK__; exit 0; }}; fi; "
        "echo __TARGET_FAIL__"
    )
    return template.format(host=host, port=port, timeout=timeout)


async def check_in_sandbox(
    sandbox: object,
    connection_info: str,
    cache_key: str = "",
    timeout: float = 3.0,
    attempts: int = 6,
    delay: float = 5.0,
) -> tuple[bool, str]:
    """Like :func:`check`, but probes from inside the solver container.

    When the tunnel lives in the container (VPN mode), the host has no route to
    the target network, so a host-side probe would report every target as dead
    and gate all bash calls shut.

    A freshly started challenge container needs a moment before its service
    listens, so a single refused connect is retried a few times; only a
    persistent failure is reported (and cached for a short time, so the next
    call re-probes instead of hammering the gate's three-strike limit).
    """
    parsed = parse_targets(connection_info)
    if not parsed:
        return True, ""
    key = f"sbx:{cache_key or parsed[0].label()}"
    now = time.time()
    cached = _cache.get(key)
    if cached:
        ttl = CACHE_TTL_S if cached[1] else NEGATIVE_TTL_S
        if now - cached[0] < ttl:
            return cached[1], cached[2]
    for attempt in range(1, max(1, attempts) + 1):
        for target in parsed:
            probe = _probe_script(target.host, target.port, max(1, int(timeout)))
            try:
                result = await sandbox.exec(probe, timeout_s=int(timeout) * 3 + 8)
            except Exception as exc:  # noqa: BLE001 - a broken probe must not gate everything
                logger.warning("in-sandbox target probe failed: %s", exc)
                continue
            out = (result.stdout or "") + (result.stderr or "")
            if "__TARGET_OK__" in out:
                _cache[key] = (time.time(), True, "")
                return True, ""
            if "__TARGET_FAIL__" not in out:
                # The probe never finished (exec timeout, container hiccup): that
                # is not evidence the target is gone, so retry instead of blaming it.
                logger.info("in-sandbox target probe inconclusive for %s", target.label())
        if attempt < attempts:
            await asyncio.sleep(delay)
    message = (
        f"TARGET DOWN: cannot reach {', '.join(t.label() for t in parsed)} "
        "(checked from inside the solver container). "
        "The challenge service is gone (instance expired or was replaced) - do NOT scan ports. "
        "Ask the coordinator to rebuild the target (spawn_swarm again / ensure_env), then retry."
    )
    _cache[key] = (time.time(), False, message)
    return False, message
