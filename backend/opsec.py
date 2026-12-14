"""Deterministic side-effect gates for solver commands.

Prompt text has no teeth.  A model that was told "stay in scope" will still curl
the wrong host at 3am; the only thing that reliably stops it is code that
inspects the command and refuses *before* bash runs.  Refusals are written in the
second person and returned as the tool result, so the next turn can route around
them (refuse = guide, not a dead end).

Three rules, cheapest first:

* destructive  - formats/disks/fork bombs: blocked for every profile.
* scope        - hosts outside the authorised set: blocked for pentest/audit.
* noise        - mass scanners and brute forcers: a warning, or a block when
                 the profile wants quiet traffic.

Everything is a pure function so it can be unit-tested without a container.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field

__all__ = ["Decision", "hosts_in", "check", "LOCAL_HOSTS"]

LOCAL_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "::1",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)

# Where the other containers on this machine live.  A sweep here is lateral
# movement into someone else's challenge, not reconnaissance of ours.
_BRIDGE = ipaddress.ip_network("172.16.0.0/12")


def _in_bridge(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.strip("[]")) in _BRIDGE
    except ValueError:
        return False

_DESTRUCTIVE = (
    (re.compile(r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+/(?:\s|$|\*)"), "rm -rf /"),
    (re.compile(r"\bmkfs(?:\.\w+)?\b"), "mkfs"),
    (re.compile(r"\bdd\b[^|;&\n]*\bof=/dev/(?:sd|nvme|hd|vd|mmcblk)"), "dd of=/dev/disk"),
    (re.compile(r">\s*/dev/(?:sd|nvme|hd|vd|mmcblk)"), "overwrite a block device"),
    (re.compile(r"\b(?:shutdown|reboot|halt|poweroff)\b"), "shutdown/reboot"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "fork bomb"),
    (re.compile(r"\bchmod\s+-R\s+777\s+/(?:\s|$)"), "chmod 777 /"),
    (re.compile(r"\bchown\s+-R\s+[^ ]+\s+/(?:\s|$)"), "chown -R /"),
)

_SQL_DESTRUCTIVE = re.compile(r"\bdrop\s+(?:database|schema)\b|\btruncate\s+table\b", re.I)

# Local, read-only introspection: `ip route get 10.254.0.1` names an address but
# touches no host, so the scope gate must not treat it as an outbound request.
_INTROSPECTION = re.compile(
    r"^\s*(?:sudo\s+)?(?:ip\s+(?:route|addr|link|neigh)|ss\b|netstat\b|ifconfig\b|route\s+-n"
    r"|cat\s+/etc/(?:hosts|resolv\.conf)|dig\s+/etc/hosts|hostname\s+-I)\b",
    re.I,
)

_NOISY = (
    (re.compile(r"\bnmap\b[^|;&\n]*-p\s*-"), "nmap 全端口扫描"),
    (re.compile(r"\bnmap\b[^|;&\n]*-p\s*1-\s*65535"), "nmap 全端口扫描"),
    (re.compile(r"\bmasscan\b"), "masscan"),
    (re.compile(r"\b(?:nmap|ffuf|gobuster|feroxbuster|dirb|nikto)\b[^|;&\n]*-T[45]\b"), "-T4/-T5"),
    (re.compile(r"\b(?:hydra|medusa|patator|ncrack)\b"), "口令爆破"),
    (re.compile(r"\bffuf\b[^|;&\n]*-w\s+/(?:usr/share|opt)/"), "大字典 ffuf"),
)

_URL_HOST = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*)://([^/\s:'\"<>]+)")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Stream wrappers look like URLs to a regex but touch no network: `php://filter`
# was read as the host "filter" and blocked eleven commands of one challenge.
_LOCAL_SCHEMES = frozenset(
    {
        "php",
        "data",
        "file",
        "phar",
        "zip",
        "glob",
        "expect",
        "zlib",
        "compress.zlib",
        "jar",
        "rar",
        "ogg",
    }
)
_HOST_PORT = re.compile(r"\b((?:[a-zA-Z0-9][a-zA-Z0-9._-]*\.)+[a-zA-Z]{2,}):\d{2,5}\b")
# `ssh user@host`, `-h host`, `--host host` and bare `nc host port` are covered
# by the two patterns above; keeping it narrow avoids matching payload strings.


@dataclass
class Decision:
    """Outcome of the gates. ``message`` is either a refusal or a warning."""

    allowed: bool = True
    message: str = ""
    reasons: list[str] = field(default_factory=list)


def hosts_in(command: str) -> set[str]:
    """Best-effort extraction of the hosts a command is going to touch."""
    hosts: set[str] = set()
    for match in _URL_HOST.finditer(command):
        if match.group(1).lower() in _LOCAL_SCHEMES:
            continue
        hosts.add(match.group(2).lower())
    for match in _IPV4.finditer(command):
        hosts.add(match.group(0))
    for match in _HOST_PORT.finditer(command):
        hosts.add(match.group(1).lower())
    return hosts


_DYNAMIC = re.compile(r"[$`{}]|\\$")


def _is_dynamic(host: str) -> bool:
    """True when the token is only part of a host: a shell variable sits in it.

    ``for p in / /login.php; do curl http://10.0.167.240$p; done`` used to be read
    as the host ``10.0.167.240$p`` and refused — a wrong refusal that cost a whole
    challenge (a-05, 2026-11-16).  We cannot know the expansion statically, so the
    gate downgrades to a warning instead of guessing.
    """
    return bool(_DYNAMIC.search(host or ""))


def _profile_flags(profile: str) -> tuple[bool, bool]:
    """(enforce_scope, quiet) for a profile."""
    key = (profile or "ctf").strip().lower()
    if key in {"pentest", "penetration", "red", "redteam", "awd", "audit"}:
        return True, True
    return False, False


def check(
    command: str,
    *,
    profile: str = "ctf",
    allowed_hosts: frozenset[str] | set[str] = frozenset(),
    allow_destructive: bool = False,
    allow_noisy: bool = False,
    block_bridge: bool = True,
) -> Decision:
    """Vet one bash command. Pure: no sandbox, no I/O."""
    text = command or ""
    enforce_scope, quiet = _profile_flags(profile)
    allowed = {h.lower() for h in allowed_hosts} | LOCAL_HOSTS

    if not allow_destructive:
        for pattern, label in _DESTRUCTIVE:
            if pattern.search(text):
                return Decision(
                    False,
                    f"[BLOCKED · 副作用闸门] 这条命令包含「{label}」，会破坏容器/宿主环境。"
                    "换成只读的等价动作（ls 代替 rm、先备份再改）。如果本题确实要求破坏性操作，"
                    "用 CTF_OPSEC_ALLOW_DESTRUCTIVE=1 显式打开。",
                )
        if enforce_scope and _SQL_DESTRUCTIVE.search(text):
            return Decision(
                False,
                "[BLOCKED · 副作用闸门] 授权渗透里不做 drop database / truncate table，"
                "改用 SELECT/计数证明数据可读即可；需要时先导出再说明影响。",
            )

    if enforce_scope and not _INTROSPECTION.search(text):
        found = hosts_in(text)
        # A bare single-label name (`http://internal:8080/`) cannot be told apart
        # from a payload string: SSRF payloads read like hostnames.  Outbound
        # hosts in practice carry a dot, so downgrade these to a warning instead
        # of burning steps on refusals that the model cannot resolve anyway.
        outside = sorted(
            h
            for h in found
            if h not in allowed and not _is_dynamic(h) and ("." in h or ":" in h)
        )
        short = sorted(
            h for h in found if h not in allowed and not _is_dynamic(h) and "." not in h and ":" not in h
        )
        uncertain = sorted(h for h in found if _is_dynamic(h))
        if outside:
            return Decision(
                False,
                "[BLOCKED · 范围闸门] 这条命令指向授权清单之外的主机："
                + "、".join(outside)
                + "。只允许 "
                + "、".join(sorted(allowed - LOCAL_HOSTS))[:200]
                + "（以及 localhost/host.docker.internal）。这一项由操作者配置"
                "（.env 里的 CTF_OPSEC_ALLOWED_HOSTS），你在 shell 里 export 不会生效："
                "该主机不在授权范围时就别打它，改用题目给的目标。",
            )
        if uncertain and not allow_noisy:
            return Decision(
                True,
                "[注意 · 范围闸门] 这条命令里的主机名含 shell 变量（"
                + "、".join(uncertain[:3])
                + "），静态看不到真实目标；先用 echo 展开确认它指向题面给的地址，再发请求。",
                ["dynamic-host"],
            )
        if short and not allow_noisy:
            return Decision(
                True,
                "[注意 · 范围闸门] 短主机名（"
                + "、".join(short[:3])
                + "）可能只是 payload 里的字符串：从沙箱里通常解析不到；"
                "如果它是题目内网服务，请通过题面给的入口（SSRF/代理）去访问。",
                ["short-host"],
            )

    if block_bridge and not _INTROSPECTION.search(text):
        # The docker bridge is where every other container on this machine lives.
        # Sweeping it looks like "recon" but it is lateral movement into other
        # challenges' containers — measured abuse: `nmap -sn 172.17.0.0/24` plus
        # curl at 172.17.0.6/0.7 while the real target was elsewhere.
        sweep = sorted(
            h for h in hosts_in(text) if _in_bridge(h) and h not in allowed and not _is_dynamic(h)
        )
        if sweep:
            return Decision(
                False,
                "[BLOCKED · 桥接网段] 这条命令指向 docker 桥接网段里的其他容器："
                + "、".join(sweep)
                + "，它们不属于本题。题目目标已经在 connection_info 里给出，"
                "直接打它即可；确有多机靶场就把它加进 .env 的 CTF_OPSEC_ALLOWED_HOSTS。",
            )

    if quiet and not allow_noisy:
        for pattern, label in _NOISY:
            if pattern.search(text):
                return Decision(
                    False,
                    f"[BLOCKED · 噪音闸门] 「{label}」会打挂目标或触发告警。先用小样本"
                    "（单个端口 / 前 100 个路径 / 单线程）确认行为，再考虑放大；"
                    "确认目标扛得住就设 CTF_OPSEC_ALLOW_NOISY=1。",
                )

    return Decision(True, "")
