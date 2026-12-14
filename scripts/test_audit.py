"""Checks for the audit profile: code tools, findings that must be real, prompt."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import profiles  # noqa: E402
from backend.agents.solver import _build_toolset  # noqa: E402
from backend.plan import Plan  # noqa: E402
from backend.prompts import ChallengeMeta, build_prompt  # noqa: E402
from backend.sandbox import ExecResult  # noqa: E402
from backend.tools.code_tool import read_code, repo_map, search_code  # noqa: E402
from backend.tools.report_tool import report_finding  # noqa: E402


class FakeSandbox:
    """Records commands and answers with canned output keyed on a substring."""

    def __init__(self, responses: dict[str, tuple[int, str, str]] | None = None) -> None:
        self.commands: list[str] = []
        self.responses = responses or {}

    async def exec(self, command: str, timeout_s: int = 120) -> ExecResult:
        self.commands.append(command)
        for key, result in self.responses.items():
            if key in command:
                return ExecResult(*result)
        return ExecResult(0, "", "")


def ctx_for(sandbox: FakeSandbox, profile: str = "audit"):
    deps = SimpleNamespace(
        sandbox=sandbox,
        challenge_name="repo",
        challenge_dir=".",
        workspace_dir="/challenge/workspace",
        plan=Plan(),
        settings=SimpleNamespace(agent_profile=profile, pocs_enabled=False),
    )
    return SimpleNamespace(deps=deps)


def check_profile() -> None:
    for alias in ("audit", "codeaudit", "审计", "代码审计", "SA"):
        assert profiles.get_profile(alias).key == "audit", alias
    assert profiles.get_profile("ctf").key == "ctf"
    assert profiles.get_profile("pentest").key == "pentest"
    text = "\n".join(profiles.render_profile("audit", has_plan_tool=True))
    assert "代码审计" in text
    assert "source" in text and "sink" in text
    assert "思维链积累" in text
    print("  profile resolves and carries the accumulation rule ok")


def check_prompt() -> None:
    meta = ChallengeMeta(name="repo", category="misc", description="audit me")
    without = build_prompt(meta, [], profile="audit")
    with_tools = build_prompt(meta, [], profile="audit", has_code_tools=True)
    assert "repo_map" not in without
    for tool in ("repo_map", "search_code", "read_code", "report_finding"):
        assert tool in with_tools, tool
    print("  prompt mentions code tools only when they are registered ok")


def check_toolset() -> None:
    def deps(profile: str):
        return SimpleNamespace(
            settings=SimpleNamespace(
                agent_profile=profile,
                fresh_solve=False,
                pocs_enabled=False,
                skills_enabled=False,
                chains_enabled=False,
            ),
            use_vision=False,
        )

    def names(built) -> set[str]:
        inner = getattr(built, "tools", None) or getattr(built, "_tools", {})
        return {getattr(t, "name", key) for key, t in inner.items()}

    audit = names(_build_toolset(deps("audit")))
    for tool in ("repo_map", "search_code", "read_code", "report_finding"):
        assert tool in audit, (tool, audit)
    ctf = names(_build_toolset(deps("ctf")))
    assert "report_finding" not in ctf, ctf
    print("  audit toolset adds the code tools; ctf does not ok")


def check_tool_guards() -> None:
    async def run() -> None:
        sandbox = FakeSandbox()
        ctx = ctx_for(sandbox)
        empty = await search_code(ctx, "   ")
        assert "EMPTY PATTERN" in empty
        assert sandbox.commands == [], sandbox.commands

        await read_code(ctx, "src/a.py", 10, 5)
        cmd = sandbox.commands[-1]
        assert "sed -n '10,129p'" in cmd, cmd
        assert "nl -ba -v 10" in cmd, cmd

        await read_code(ctx, "src/a.py", 1, 99999)
        assert "1,400p" in sandbox.commands[-1], sandbox.commands[-1]

        await repo_map(ctx, "src", 9)
        assert "-maxdepth 4" in sandbox.commands[-1], sandbox.commands[-1]

        nomatch = FakeSandbox({"rg ": (1, "", "")})
        out = await search_code(ctx_for(nomatch), "executeQuery\\(")
        assert "NO MATCH" in out, out

        missing = FakeSandbox({"__NOFILE__": (0, "__NOFILE__\n", "")})
        out2 = await report_finding(
            ctx_for(missing), "sqli", "high", "nope.py", 3, "query = 'x' + name", "rce"
        )
        assert "no such file" in out2, out2

    asyncio.run(run())
    print("  search/read/repo_map clamp input; missing files rejected ok")


def check_finding_gate() -> None:
    region = (
        "     1\tdef handler(request):\n"
        "     2\t    name = request.args['name']\n"
        "     3\t    cur.execute('select * from users where n = %s' % name)\n"
    )

    async def run() -> None:
        good = FakeSandbox(
            {
                "grep -c": (0, "1\n", ""),
                "sed -n '1,6p'": (0, region, ""),
                "cat >>": (0, "", ""),
            }
        )
        out = await report_finding(
            ctx_for(good),
            "SQL injection in handler",
            "high",
            "app.py",
            3,
            "cur.execute('select * from users where n = %s' % name)",
            "read the users table",
            flow="request.args['name'] → handler → cur.execute",
            poc="curl 'http://x/?name=1%20or%201=1'",
        )
        assert "FINDING RECORDED" in out, out
        assert "1 finding(s)" in out, out
        write_cmd = [c for c in good.commands if "cat >>" in c][-1]
        assert "audit/findings.md" in write_cmd and "SQL injection" in write_cmd

        bad = FakeSandbox({"sed -n '1,6p'": (0, region, "")})
        rejected = await report_finding(
            ctx_for(bad), "made up", "high", "app.py", 3, "os.system(cmd)", "rce"
        )
        assert "FINDING REJECTED" in rejected, rejected
        assert not [c for c in bad.commands if "cat >>" in c]

        short = await report_finding(ctx_for(bad), "x", "high", "app.py", 3, "x=1", "rce")
        assert "SNIPPET TOO SHORT" in short, short

        sev = await report_finding(ctx_for(bad), "x", "urgent", "app.py", 3, region, "rce")
        assert "BAD SEVERITY" in sev, sev

    asyncio.run(run())
    print("  findings must quote the file at that line, else rejected ok")


def main() -> int:
    check_profile()
    check_prompt()
    check_toolset()
    check_tool_guards()
    check_finding_gate()
    print("ALL AUDIT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
