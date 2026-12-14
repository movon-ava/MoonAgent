"""Tell "I touched the target" apart from "I built something locally".

Why this exists
---------------
The 2026-11-17 offline run showed a systematic failure mode: on ``e2-04`` the
solver ran 118 bash commands, 73 of them (62%) never mentioned the challenge
host -- it was reproducing the vm2 sandbox locally, printing into its own
terminal, and reading its own echoes back.  Every one of those echoes looked
like "new information" to ``ProgressTracker`` (>= 3 fresh lines) and like
"grounded" to ``OutputLedger``, so the agent could loop for 128 steps without
the stall detector ever firing, and could even "prove" a flag by printing it
itself.

This module is deliberately dumb and local: a command/observation is *target
side* only when the challenge host literally appears in it.  Anything that
mentions only loopback is *local*.  Everything else is *unknown* (writing a
script, reading a file) and keeps the old, line-novelty behaviour.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

TARGET = "target"
LOCAL = "local"
UNKNOWN = "unknown"

_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Dotted hostnames, including the `target: host:port` lines that CTF² returns.
# The previous fallback split the whole string on ":" and registered the label
# ("target") as a host, so the egress lock allowed the wrong name and the real
# target stayed blocked.
_HOSTNAME = re.compile(
    r"(?<![A-Za-z0-9_.-])((?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,63})(?![A-Za-z0-9.-])"
)
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::1", "[::1]")
_HOST_IN_URL = re.compile(r"[a-z][a-z0-9+.-]*://([^/\s:'\"<>]+)", re.I)


def target_hosts(connection_info: object) -> tuple[str, ...]:
    """Hosts we are allowed/likely to touch, derived from ``connection_info``.

    ``connection_info`` is whatever the challenge loader produced: a string, a
    list of strings, or a dict with url/host keys.  We only need the host parts.
    """
    found: list[str] = []

    def eat(value: object) -> None:
        if value is None:
            return
        if isinstance(value, str):
            for match in _HOST_IN_URL.finditer(value):
                found.append(match.group(1))
            for match in _IPV4.findall(value):
                found.append(match)
            for match in _HOSTNAME.finditer(value):
                found.append(match.group(1))
        elif isinstance(value, dict):
            for item in value.values():
                eat(item)
        elif isinstance(value, Iterable):
            for item in value:
                eat(item)

    eat(connection_info)
    out: list[str] = []
    for host in found:
        host = host.strip().strip("[]").rstrip(".")
        if not host or host.lower() in _LOCAL_HOSTS:
            continue
        if host not in out:
            out.append(host)
    return tuple(out)


def classify(
    tool: str,
    args: object,
    result: str = "",
    hosts: Sequence[str] = (),
) -> str:
    """Return ``target`` / ``local`` / ``unknown`` for one tool call.

    Target wins over local: a command that pokes 127.0.0.1 *and* the challenge
    host is still target side (the interesting half is the remote one).
    """
    text = f"{args if isinstance(args, str) else repr(args)} {result or ''}"
    lowered = text.lower()
    for host in hosts:
        if host and host.lower() in lowered:
            return TARGET
    if any(marker in lowered for marker in _LOCAL_HOSTS):
        return LOCAL
    if tool != "bash":
        return UNKNOWN
    return UNKNOWN


def is_target_side(side: str) -> bool:
    return side == TARGET
