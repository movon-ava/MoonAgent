#!/usr/bin/env python3
"""Offline self-test for the arena package: run this before zipping.

Checks (all offline, no network needed):
  1. run.yaml parses, has `agent:` and that file exists under agents/
  2. every skills/*/SKILL.md has frontmatter with name + when + triggers
  3. tools/*.py compile and `--help` works
  4. report.py builds a report from a fake TARGET_ENDPOINT, flags/evidence land in it
  5. the zip root contains run.yaml (not a nested directory)

Usage:  python scripts/check_arena_pkg.py [--pkg F:\\ctf_agent\\arena\\pkg]
"""

from __future__ import annotations

import argparse
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check_run_yaml(pkg: Path, problems: list[str]) -> None:
    run_yaml = pkg / "run.yaml"
    if not run_yaml.exists():
        problems.append("run.yaml missing at package root")
        return
    text = run_yaml.read_text(encoding="utf-8")
    agent = ""
    for line in text.splitlines():
        if line.startswith("agent:"):
            agent = line.split(":", 1)[1].strip()
    if not agent:
        problems.append("run.yaml has no `agent:` field")
        return
    role = pkg / "agents" / f"{agent}.md"
    if not role.exists():
        problems.append(f"run.yaml says agent={agent} but agents/{agent}.md is missing")
    if "prompt:" not in text:
        problems.append("run.yaml has no `prompt:` block")
    print(f"  run.yaml ok: agent={agent} role={role.exists()}")


def check_skills(pkg: Path, problems: list[str]) -> None:
    skills = sorted((pkg / "skills").glob("*/SKILL.md"))
    if not skills:
        problems.append("no skills/*/SKILL.md")
        return
    for path in skills:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            problems.append(f"{path.parent.name}: missing frontmatter")
            continue
        front = text.split("---", 2)[1]
        for key in ("name:", "when:", "triggers:"):
            if key not in front:
                problems.append(f"{path.parent.name}: frontmatter lacks {key}")
    print(f"  skills ok: {len(skills)} playbooks ({', '.join(p.parent.name for p in skills)})")


def check_tools(pkg: Path, problems: list[str]) -> None:
    tools = sorted((pkg / "tools").glob("*.py"))
    for path in tools:
        try:
            py_compile.compile(str(path), doraise=True, cfile=str(Path(tempfile.gettempdir()) / f"{path.stem}.pyc"))
        except py_compile.PyCompileError as exc:
            problems.append(f"{path.name}: does not compile: {exc.msg}")
            continue
        result = subprocess.run(  # noqa: S603 - fixed interpreter, our own files
            [sys.executable, str(path), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if result.returncode not in (0, 2):
            problems.append(f"{path.name}: --help exited {result.returncode}: {result.stderr[-200:]}")
    print(f"  tools ok: {len(tools)} scripts")


def check_report_flow(pkg: Path, problems: list[str], work: Path) -> None:
    env = dict(os.environ)
    env["TARGET_ENDPOINT"] = "http://10.1.1.1\nhttp://10.1.1.2:8080"
    env["ARENA_REPORT"] = str(work / "report.md")
    env["ARENA_STATE"] = str(work / ".state.json")
    py = sys.executable
    report = str(pkg / "tools" / "report.py")
    steps = [
        [py, report, "init"],
        [py, report, "set", "T1", "--title", "SkillHub", "--status", "progress", "--pinch", "plugin_id 归属未校验"],
        [py, report, "add", "T1", "--kind", "evidence", "--title", "POST /api/v1/plugins", "--text", "HTTP/1.1 200 OK\n{\"version\":\"9.9.9\"}"],
        [py, report, "set", "T1", "--flag", "flag{test_abc}", "--source", "GET /api/v1/plugins/1"],
        [py, report, "set", "T1", "--status", "solved", "--path-step", "登录审计账号", "--path-step", "复用 plugin_id 发高版本"],
        [py, report, "check"],
    ]
    for step in steps:
        result = subprocess.run(  # noqa: S603 - fixed interpreter, our own files
            step,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            env=env,
            check=False,
        )
        if result.returncode not in (0, 1):
            problems.append(f"report.py {' '.join(step[2:])} exited {result.returncode}: {result.stderr[-300:]}")
    text = (work / "report.md").read_text(encoding="utf-8") if (work / "report.md").exists() else ""
    for needle in ("靶标 T1", "flag{test_abc}", "plugin_id 归属未校验", "登录审计账号", "已排除"):
        if needle not in text:
            problems.append(f"rendered report lacks {needle!r}")
    if "T2" not in text:
        problems.append("rendered report lacks the second target section")
    print(f"  report flow ok: {len(text)} bytes rendered")


def check_zip(pkg: Path, problems: list[str], work: Path) -> None:
    target = work / "Agent.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(pkg.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(pkg).as_posix())
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
    if "run.yaml" not in names:
        problems.append(f"zip root lacks run.yaml (first entries: {names[:5]})")
    print(f"  zip ok: {len(names)} entries, {target.stat().st_size} bytes")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pkg", default=str(ROOT / "arena" / "pkg"))
    args = parser.parse_args()
    pkg = Path(args.pkg)
    if not pkg.exists():
        print(f"package not found: {pkg}")
        return 2

    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        print("checking arena package", pkg)
        check_run_yaml(pkg, problems)
        check_skills(pkg, problems)
        check_tools(pkg, problems)
        check_report_flow(pkg, problems, work)
        check_zip(pkg, problems, work)

    if problems:
        print("\nPROBLEMS:")
        for item in problems:
            print(f"  - {item}")
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False))
        return 1
    print("\nall checks passed")
    print(json.dumps({"ok": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
