"""Code-reading tools for the audit profile.

Auditing is not probing: the object is a repository, the workflow is
"outline it, grep it, read it, trace it", and the output that matters is a
finding that points at a real file:line with a real data flow. These three
tools cover the first three steps; `report_finding` covers the last one.
"""

from __future__ import annotations

import shlex

from pydantic_ai import RunContext

from backend.deps import SolverDeps
from backend.tools.core import do_bash

__all__ = ["repo_map", "read_code", "search_code"]

# Repos are read a page at a time; a full dump would flood the context and is
# never what the caller needs for a single hypothesis.
_READ_DEFAULT = 120
_READ_MAX = 400
_SEARCH_MAX = 120


def _q(path: str) -> str:
    return shlex.quote(path or ".")


async def repo_map(ctx: RunContext[SolverDeps], path: str = ".", depth: int = 2) -> str:
    """Outline a repository before reading any of it.

    Shows the directory skeleton, the file-type census, the build/manifest
    files and the usual entrypoint candidates (routes, controllers, handlers,
    CLI mains). Call this first on any audit task; it replaces a dozen `ls`
    round-trips and tells you which language and framework you are dealing
    with.

    Args:
        path: repository root inside the sandbox, default the working dir.
        depth: how deep the directory skeleton goes (1-4).
    """
    depth = max(1, min(int(depth or 2), 4))
    root = _q(path)
    cmd = (
        f"cd {root} 2>/dev/null || {{ echo 'NO SUCH DIR: {path}'; exit 0; }}; "
        "echo '--- tree'; "
        f"find . -maxdepth {depth} -type d -not -path '*/.git*' -not -path '*/node_modules*' "
        "| sed 's|^\\./||' | sort | head -60; "
        "echo '--- types'; "
        "find . -type f -not -path '*/.git/*' -not -path '*/node_modules/*' "
        "| sed 's/.*\\.//' | sort | uniq -c | sort -rn | head -15; "
        "echo '--- manifests'; "
        "find . -maxdepth 3 -type f \\( -name pom.xml -o -name build.gradle -o -name build.gradle.kts "
        "-o -name package.json -o -name requirements.txt -o -name pyproject.toml -o -name go.mod "
        "-o -name Cargo.toml -o -name composer.json -o -name '*.csproj' -o -name Gemfile \\) "
        "-not -path '*/node_modules/*' | head -12; "
        "echo '--- entrypoints'; "
        "grep -rIl --exclude-dir=.git --exclude-dir=node_modules -E "
        "'@(app|router|bp)\\.(route|get|post)|@RestController|@RequestMapping|"
        "http\\.HandleFunc|@app\\.(get|post)|router\\.(get|post)|def main\\(' . 2>/dev/null | head -15; "
        "echo '--- size'; du -sh . 2>/dev/null; find . -type f -not -path '*/.git/*' | wc -l"
    )
    return await do_bash(ctx.deps.sandbox, cmd, timeout_seconds=90)


async def search_code(
    ctx: RunContext[SolverDeps],
    pattern: str,
    path: str = ".",
    glob: str = "",
    context: int = 3,
) -> str:
    """Search the repository (ripgrep with a grep fallback).

    Use it to find where a value enters (`request.args`, `req.body`, `params[`),
    where it reaches a dangerous call (`exec(`, `Runtime.exec`, `eval(`, `query(`),
    and whether a sanitiser sits in between. Match on identifiers, not phrases.

    Args:
        pattern: ripgrep/grep regular expression.
        path: directory or file to search.
        glob: optional filename filter, e.g. ``*.py`` or ``*.java``.
        context: lines of context around each hit (0-8).
    """
    if not (pattern or "").strip():
        return "EMPTY PATTERN — give a regular expression, e.g. 'executeQuery\\('."
    context = max(0, min(int(context or 0), 8))
    g = f"-g {shlex.quote(glob)} " if glob else ""
    cmd = (
        f"cd {_q(path)} 2>/dev/null || {{ echo 'NO SUCH PATH: {path}'; exit 0; }}; "
        f"if command -v rg >/dev/null 2>&1; then "
        f"rg -n --no-heading -C {context} {g}--max-count 8 -- {shlex.quote(pattern)} . "
        f"2>/dev/null | head -{_SEARCH_MAX * 4}; "
        f"else grep -rn -C {context} --exclude-dir=.git --exclude-dir=node_modules "
        f"{('--include=' + shlex.quote(glob) + ' ') if glob else ''}"
        f"-m 8 -E -- {shlex.quote(pattern)} . 2>/dev/null | head -{_SEARCH_MAX * 4}; fi"
    )
    out = await do_bash(ctx.deps.sandbox, cmd, timeout_seconds=90)
    if "NO SUCH PATH" in out:
        return out
    body = out.strip()
    if not body or "exit 1" in out.splitlines()[0] and len(out.splitlines()) <= 2:
        return (
            f"NO MATCH for {pattern!r} under {path}. Try a broader fragment "
            "(the identifier alone, not a full expression) or check the language's "
            "idiom for the same operation."
        )
    return out


async def read_code(
    ctx: RunContext[SolverDeps],
    path: str,
    start: int = 1,
    end: int = 0,
) -> str:
    """Read a file with line numbers, one page at a time.

    Pages keep the context small and make findings citable: a finding is
    `file:line`, so read the region you are about to cite and copy the exact
    line into the report.

    Args:
        path: file path inside the sandbox.
        start: first line, 1-based.
        end: last line; 0 means start + 120.
    """
    start = max(1, int(start or 1))
    end = int(end or 0)
    if end <= start:
        end = start + _READ_DEFAULT - 1
    if end - start > _READ_MAX:
        end = start + _READ_MAX - 1
    cmd = (
        f"test -f {_q(path)} || {{ echo 'NO SUCH FILE: {path}'; exit 0; }}; "
        f"sed -n '{start},{end}p' {_q(path)} | nl -ba -v {start} | sed -n '1,{_READ_MAX}p'"
    )
    return await do_bash(ctx.deps.sandbox, cmd, timeout_seconds=60)
