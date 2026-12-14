"""Offline checks for the role runner's guards (no model calls)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import role_agent as role  # noqa: E402

CHECKS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append(f"{'PASS' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        raise AssertionError(f"{name}: {detail}")


class Ctx:
    def __init__(self, deps: role.ReaderDeps) -> None:
        self.deps = deps


def call(tool, deps, **kwargs):
    return asyncio.run(tool(Ctx(deps), **kwargs))


def main() -> int:
    sandbox = Path(__file__).resolve().parent.parent / "logs" / "_role_fixture"
    sandbox.mkdir(parents=True, exist_ok=True)
    inside = sandbox / "note.md"
    inside.write_text("# 标题\n第一行内容\n第二行 token=abc\n", encoding="utf-8")
    secret = sandbox.parent / "_role_secret.txt"
    secret.write_text("do not read me", encoding="utf-8")

    deps = role.ReaderDeps(roots=[sandbox])
    list_dir, read_file, search = role._toolset()

    listing = call(list_dir, deps, path=".")
    check("list_dir shows the fixture", "note.md" in listing, listing)

    body = call(read_file, deps, path="note.md", start=1, end=2)
    check("read_file numbers lines", body.splitlines()[0].strip() == "1 # 标题", body)
    check("read_file respects end", "第二行" not in body, body)
    check("read counter increments", deps.reads == 1, str(deps.reads))

    hits = call(search, deps, pattern="token=abc", path=".")
    check("search finds the line", "token=abc" in hits, hits)
    missing = call(search, deps, pattern="zzz-not-here", path=".")
    check("search reports no match", "no match" in missing, missing)

    escape = call(read_file, deps, path="../_role_secret.txt")
    check("path guard blocks escaping root", "outside the allowed roots" in escape, escape)

    absolute_escape = str(secret)
    escape_abs = call(read_file, deps, path=absolute_escape)
    check("path guard blocks absolute escape", "outside the allowed roots" in escape_abs, escape_abs)

    nested = sandbox / "sub"
    nested.mkdir(exist_ok=True)
    (nested / "a.py").write_text("print('hi')\n", encoding="utf-8")
    rel = call(read_file, deps, path="sub/a.py")
    check("relative paths resolve under the first root", "print('hi')" in rel, rel)

    missing_file = call(read_file, deps, path="nope.md")
    check("missing file is a message not a crash", "no such file" in missing_file, missing_file)

    roots = role.parse_roots(f"{sandbox},{ROOT / 'no-such-dir'}")
    check("parse_roots keeps existing dirs", roots == [sandbox], str(roots))
    check("parse_roots falls back to repo root", role.parse_roots("") == [ROOT], str(role.parse_roots("")))

    prompts = role.ROLE_PROMPTS
    check("three roles defined", set(prompts) == {"extract", "review", "analyse"}, str(sorted(prompts)))
    check("extractor asks for both knowledge kinds", "事实型" in prompts["extract"] and "程序型" in prompts["extract"])
    check("reviewer demands evidence", "file:line" in prompts["review"])
    check("default model is the relay one", role.DEFAULT_MODEL.startswith("noxbin-gpt/"), role.DEFAULT_MODEL)

    for path in (inside, nested / "a.py", secret):
        path.unlink(missing_ok=True)
    (nested).rmdir()
    sandbox.rmdir()

    for line in CHECKS:
        print(line)
    print(f"\n{len(CHECKS)} checks, all passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
