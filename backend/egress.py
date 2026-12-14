"""Container egress rules: a challenge run may talk to its target, nothing else.

Why this exists
---------------
``WEB_FETCH_ENABLED=0`` only removes the *tool*.  The shell is the real door: on
2026-11-19 an audit trace of ``Digital is a Scam`` ran ``apt-get install ngspice``
and ``pip install ngspyce``, and a test run of ``scripts/test_audit_e2e.py``
pulled a package from the network.  Both prove the container reaches the public
internet, so a solver that decides to "look up the writeup" can do it with
``curl`` and no tool at all.

The rule set below keeps the run usable and closes that door:

* loopback (local services the challenge starts itself),
* established/related traffic (answers to connections we already allowed),
* DNS (the target is usually a hostname, and resolving it is not a leak),
* the target's own addresses, resolved on the host at start time,
* RFC1918 ranges (lab targets live there; a public writeup site does not),
* everything else is rejected.

The rules are installed inside the container, so they also hold for a solver that
spawns a subprocess, uses a Python HTTP client, or runs a tool we never wrapped.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable, Sequence

#: Everything the run is allowed to reach, beyond what it resolves itself.
_DNS_PORTS = (53,)

#: Private/served ranges a lab target may legitimately live in.
_PRIVATE_NETS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)

#: Kept empty on purpose. 169.254.169.254 (the cloud metadata endpoint) used to
#: be listed here "just in case"; it is the classic SSRF target and no CTF
#: challenge needs it, so allowing it would hand back exactly the door this
#: module exists to close. Add an address only with a challenge that needs it.
_ALWAYS_ALLOWED: tuple[str, ...] = ()


def resolve(hosts: Iterable[str]) -> list[str]:
    """Resolve hostnames to addresses, skipping anything that does not resolve."""
    out: list[str] = []
    for host in hosts:
        host = str(host or "").strip().strip("[]").rstrip(".")
        if not host:
            continue
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            if host not in out:
                out.append(host)
            continue
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            continue
        for info in infos:
            addr = info[4][0]
            if addr not in out:
                out.append(addr)
    return out


def is_private(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in net for net in _PRIVATE_NETS)


def build_rules(target_ips: Sequence[str], *, allow_private: bool = False) -> list[str]:
    """The iptables commands that lock the container down.

    ``allow_private`` is for lab targets that genuinely live in RFC1918 (a
    vulhub compose network).  A public CTF target must leave it false: the host
    gateway is private too, and a solver that finds the host's HTTP proxy can
    fetch a writeup through it while every public address stays rejected.

    Pure function on purpose: the rules are unit-tested without Docker, and the
    one thing that must never happen is shipping a rule set that silently allows
    everything (a missing ``-j REJECT`` looks exactly like no rules at all).
    """
    rules = [
        # Start from a known state: a retried start must not stack rules.
        "iptables -F OUTPUT 2>/dev/null || true",
        "iptables -A OUTPUT -o lo -j ACCEPT",
        "iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
    ]
    for port in _DNS_PORTS:
        rules.append(f"iptables -A OUTPUT -p udp --dport {port} -j ACCEPT")
        rules.append(f"iptables -A OUTPUT -p tcp --dport {port} -j ACCEPT")
    for addr in target_ips:
        rules.append(f"iptables -A OUTPUT -d {addr} -j ACCEPT")
    if allow_private:
        for net in _PRIVATE_NETS:
            rules.append(f"iptables -A OUTPUT -d {net} -j ACCEPT")
    for addr in _ALWAYS_ALLOWED:
        rules.append(f"iptables -A OUTPUT -d {addr} -j ACCEPT")
    rules.append("iptables -A OUTPUT -p icmp -j ACCEPT")
    # The lock itself.
    rules.append("iptables -A OUTPUT -j REJECT")
    return rules


def script(target_ips: Sequence[str], *, allow_private: bool = False) -> str:
    """A shell script that installs the rules and proves they took effect."""
    body = "\n".join(build_rules(target_ips, allow_private=allow_private))
    return (
        "set -e\n"
        f"{body}\n"
        # Prove the lock is in place rather than trusting exit codes: a container
        # without NET_ADMIN fails every rule above, and the run must then be
        # treated as unprotected instead of silently becoming open.
        "iptables -C OUTPUT -j REJECT\n"
    )
