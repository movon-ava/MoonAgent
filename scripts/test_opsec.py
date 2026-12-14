"""Checks for the deterministic side-effect gates and the on-disk plan."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import opsec  # noqa: E402
from backend.plan import Plan  # noqa: E402
from backend.tools.plan_tool import plan_path, restore_plan, save_plan  # noqa: E402


class FakeSandbox:
    def __init__(self) -> None:
        self.files: dict[str, str] = {}

    async def write_file(self, path: str, content: str) -> None:
        self.files[path] = content

    async def read_file(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]


def deps(**overrides):
    settings = SimpleNamespace(
        opsec_mode="auto",
        agent_profile="ctf",
        opsec_allowed_hosts="",
        opsec_allow_destructive=False,
        opsec_allow_noisy=False,
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return SimpleNamespace(settings=settings, connection_info={"target": "10.0.0.5:8080"}, plan=Plan(), sandbox=FakeSandbox(), workspace_dir="/challenge/workspace")


def gate(command: str, **overrides) -> opsec.Decision:
    from backend.tools.sandbox import _opsec_gate

    return _opsec_gate(deps(**overrides), command)


def check_hosts() -> None:
    hosts = opsec.hosts_in("curl -s http://10.1.2.3:8080/x; nc 10.4.5.6 22; ssh root@db.internal.example:2222")
    assert "10.1.2.3" in hosts, hosts
    assert "10.4.5.6" in hosts, hosts
    assert "db.internal.example" in hosts, hosts
    assert opsec.hosts_in("grep -r 'http://' .") == set(), opsec.hosts_in("grep -r 'http://' .")
    print("  hosts_in extracts URL/IP/host:port ok")


def check_destructive() -> None:
    for command in (
        "rm -rf /",
        "mkfs.ext4 /dev/sda1",
        "dd if=/dev/zero of=/dev/sda bs=1M",
        ":(){ :|:& };:",
        "shutdown -h now",
    ):
        verdict = gate(command)
        assert not verdict.allowed, (command, verdict)
        assert "BLOCKED" in verdict.message, verdict.message
    print("  destructive commands blocked ok")


def check_sql() -> None:
    assert gate("mysql -e 'drop database prod'").allowed, "ctf may need it"
    assert not gate("mysql -e 'drop database prod'", agent_profile="pentest").allowed
    assert gate("curl -s -X POST http://10.0.0.5/login -d \"id=1' OR '1'='1\"").allowed
    print("  sql destruction only blocked for pentest ok")


def check_scope() -> None:
    allowed = gate("curl -s http://10.0.0.5:8080/admin", agent_profile="pentest")
    assert allowed.allowed, allowed
    outside = gate("curl -s http://8.8.8.8/v1", agent_profile="pentest")
    assert not outside.allowed, outside
    assert "8.8.8.8" in outside.message
    # A CTF run may touch whatever host the sandbox can reach.
    assert gate("curl -s http://8.8.8.8/v1", agent_profile="ctf").allowed
    # The allowlist can be extended without code changes.
    extended = gate("curl -s http://8.8.8.8/v1", agent_profile="pentest", opsec_allowed_hosts="8.8.8.8")
    assert extended.allowed, extended
    # Local introspection names addresses but touches nothing: never scope-blocked.
    for cmd in ("ip route get 10.254.0.1", "ss -lntup", "cat /etc/hosts", "ip addr show"):
        d = gate(cmd, agent_profile="pentest")
        assert d.allowed, (cmd, d.message)
    print("  scope gate only bites pentest/audit ok")


def check_dynamic_hosts() -> None:
    """A shell variable inside the host is unknown, not out of scope.

    a-05 (2026-11-16) lost its whole budget to this: the loop below was read as
    the host ``10.0.167.240$p`` and refused, so the model never swept the site.
    """
    loop = gate(
        "for p in / /login.php /robots.txt; do curl -s http://10.0.0.5$p; done",
        agent_profile="pentest",
    )
    assert loop.allowed, loop.message
    assert "shell 变量" in loop.message, loop.message
    assert "dynamic-host" in loop.reasons, loop.reasons
    # An explicit out-of-scope host is still refused even next to a variable one.
    mixed = gate("curl http://10.0.0.5$p; curl http://8.8.8.8/", agent_profile="pentest")
    assert not mixed.allowed, mixed
    assert "8.8.8.8" in mixed.message
    print("  dynamic hosts warn instead of blocking ok")


def check_wrappers_and_short_hosts() -> None:
    """Stream wrappers are not hosts; a bare name is a warning, not a refusal.

    Both fired for real on 2026-11-17: ``php://filter`` was read as the host
    "filter" (11 refused commands in b-01) and ``http://internal:8080/`` was
    refused although it was an SSRF payload aimed at the in-scope target.
    """
    wrapper = gate(
        'curl -s --get --data-urlencode "lang=php://filter/convert.base64-encode/resource=index" '
        "http://10.0.0.5/services.php",
        agent_profile="pentest",
    )
    assert wrapper.allowed, wrapper.message
    assert not wrapper.reasons, wrapper.reasons
    assert opsec.hosts_in("php://filter/convert.base64-encode/resource=index") == set()
    short = gate(
        'curl -s http://internal:8080/ -x http://10.0.0.5/tunnel.php',
        agent_profile="pentest",
    )
    assert short.allowed, short.message
    assert "short-host" in short.reasons, short.reasons
    # A real FQDN or IP outside the list is still refused.
    for bad in ("curl -s http://evil.example.com/x", "curl -s http://8.8.8.8/"):
        decision = gate(bad, agent_profile="pentest")
        assert not decision.allowed, decision
    print("  stream wrappers and short hostnames ok")


def check_noisy() -> None:
    assert gate("nmap -p- 10.0.0.5").allowed, "ctf keeps full scanning"
    blocked = gate("nmap -p- 10.0.0.5", agent_profile="pentest")
    assert not blocked.allowed, blocked
    assert "小样本" in blocked.message, blocked.message
    ok = gate("nmap -p- 10.0.0.5", agent_profile="pentest", opsec_allow_noisy=True)
    assert ok.allowed, ok
    sample = gate("nmap -p 80,443 10.0.0.5", agent_profile="pentest")
    assert sample.allowed, sample
    print("  noise gate blocks mass scans for pentest ok")


def check_off_switch() -> None:
    assert gate("rm -rf /", opsec_mode="off").allowed
    assert gate("rm -rf /", opsec_allow_destructive=True).allowed
    print("  opt-outs work ok")


def check_plan_roundtrip() -> None:
    plan = Plan()
    plan.set_hypothesis("the sink is in upload.py")
    plan.note_ruled_out("sqli on /login: 403")
    plan.note_evidence("header X-Debug: 1")
    plan.set_todos("- [x] map routes\n- [ ] test upload")
    payload = json.loads(json.dumps(plan.to_dict()))

    restored = Plan()
    assert restored.load_dict(payload)
    assert restored.hypothesis == plan.hypothesis
    assert restored.ruled_out == plan.ruled_out
    assert restored.evidence == plan.evidence
    assert restored.todos == plan.todos
    assert restored.revisions == plan.revisions
    assert not Plan().load_dict("nope")
    print("  plan to_dict/load_dict round-trips ok")


def check_plan_persistence() -> None:
    async def run() -> None:
        first = deps()
        first.plan.set_hypothesis("jwt secret is weak")
        first.plan.note_ruled_out("default creds")
        assert await save_plan(first)
        path = plan_path(first)
        assert path == "/challenge/workspace/.ctf-plan.json", path
        assert path in first.sandbox.files

        second = deps()
        second.sandbox = first.sandbox
        assert await restore_plan(second)
        assert second.plan.hypothesis == "jwt secret is weak"
        assert second.plan.ruled_out == ["default creds"]

        missing = deps()
        assert not await restore_plan(missing)
        broken = deps()
        broken.sandbox.files[plan_path(broken)] = "{not json"
        assert not await restore_plan(broken)

    asyncio.run(run())
    print("  plan survives a process restart ok")


def check_gate_is_wired() -> None:
    from backend.tools.sandbox import bash

    class Ctx:
        def __init__(self, deps_obj):
            self.deps = deps_obj

    async def run() -> None:
        fake = deps(agent_profile="pentest")
        result = await bash(Ctx(fake), "rm -rf /", 30)
        assert "BLOCKED" in result, result

    asyncio.run(run())
    print("  bash tool refuses before executing ok")


def check_evidence_quote() -> None:
    from backend.submit_guard import SubmitGuard
    from backend.tools.flag import submit_flag

    guard = SubmitGuard()
    # ``target`` is what a call that actually touched the challenge host records;
    # the quote check reads the target ledger only, so label it like the real tool.
    guard.ledger.record(
        "HTTP/1.1 200 OK\nX-Debug: ofbiz-admin\nflag{f3b647e5-6cad-43a4}\n", source="target"
    )
    assert guard.ledger.quote_found("X-Debug: ofbiz-admin"), "verbatim line must match"
    assert not guard.ledger.quote_found("the server returned an admin token"), "paraphrase must not match"

    calls: list[str] = []

    async def submit(value: str):
        calls.append(value)
        return "CORRECT — ok", True

    def ctx_for(profile: str):
        d = SimpleNamespace(
            plan=Plan(),
            no_submit=False,
            practice_mode=False,
            challenge_name="lab",
            submit_fn=submit,
            submit_guard=guard,
            settings=SimpleNamespace(
                require_flag_evidence=True,
                evidence_gate="off",
                fresh_solve=True,
                agent_profile=profile,
            ),
        )
        return SimpleNamespace(deps=d)

    async def run() -> None:
        blocked = await submit_flag(ctx_for("pentest"), "flag{deadbeef}", "服务返回了 flag")
        assert "EVIDENCE UNVERIFIED" in blocked, blocked
        assert calls == [], calls
        ctf = await submit_flag(ctx_for("ctf"), "flag{deadbeef}", "解出来的")
        assert ctf.startswith("CORRECT"), ctf
        quoted = await submit_flag(
            ctx_for("pentest"), "flag{deadbeef}", "X-Debug: ofbiz-admin"
        )
        assert quoted.startswith("CORRECT"), quoted

    asyncio.run(run())
    print("  evidence must quote real output for pentest ok")


def main() -> int:
    check_hosts()
    check_destructive()
    check_sql()
    check_scope()
    check_dynamic_hosts()
    check_wrappers_and_short_hosts()
    check_noisy()
    check_off_switch()
    check_plan_roundtrip()
    check_plan_persistence()
    check_gate_is_wired()
    check_evidence_quote()
    print("ALL OPSEC CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
