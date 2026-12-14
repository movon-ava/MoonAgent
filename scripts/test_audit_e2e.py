"""End-to-end smoke test for the audit profile on a deliberately vulnerable repo.

Run:  .venv\\Scripts\\python.exe scripts\\test_audit_e2e.py
"""

from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

from backend import deadline
from backend.agents.solver import Solver
from backend.config import Settings
from backend.cost_tracker import CostTracker
from backend.prompts import ChallengeMeta

LAB = Path("logs") / "audit-lab"
APP = textwrap.dedent(
    '''\
    import sqlite3
    import subprocess

    from flask import Flask, request

    app = Flask(__name__)


    @app.route("/user")
    def user():
        name = request.args.get("name", "")
        conn = sqlite3.connect("app.db")
        rows = conn.execute("select * from users where name = '%s'" % name).fetchall()
        return str(rows)


    @app.route("/ping")
    def ping():
        host = request.args.get("host", "127.0.0.1")
        out = subprocess.check_output("ping -c 1 " + host, shell=True)
        return out


    if __name__ == "__main__":
        app.run(port=5000)
    '''
)
REQUIREMENTS = "flask==3.0.0\n"


def prepare() -> Path:
    distfiles = LAB / "distfiles"
    distfiles.mkdir(parents=True, exist_ok=True)
    (distfiles / "app.py").write_text(APP, encoding="utf-8")
    (distfiles / "requirements.txt").write_text(REQUIREMENTS, encoding="utf-8")
    (LAB / "metadata.yml").write_text(
        textwrap.dedent(
            """\
            name: audit-lab
            category: misc
            value: 10
            description: |
              瀹¤ distfiles/app.py 杩欎釜 Flask 搴旂敤锛氭壘鍑虹湡瀹炲彲鍒╃敤鐨勬紡娲烇紝
              姣忔潯鐢?report_finding 璁板綍锛坒ile:line + 鍘熸牱浠ｇ爜鐗囨锛夈€?            tags: [audit]
            """
        ),
        encoding="utf-8",
    )
    return LAB


async def main() -> None:
    lab = prepare()
    settings = Settings()
    settings.agent_profile = "audit"
    spec = next((part.strip() for part in settings.default_models.split(",") if part.strip()), "")
    solver = Solver(
        model_spec=spec or "deepseek/deepseek-v4.1-flash",
        challenge_dir=str(lab),
        meta=ChallengeMeta.from_yaml(lab / "metadata.yml"),
        ctfd=None,
        cost_tracker=CostTracker(),
        settings=settings,
    )
    deadline.set_budget(240)
    try:
        await solver.start()
        print("--- app.py in sandbox ---")
        probe = await solver.sandbox.exec("cat -n /challenge/distfiles/app.py | head -30")
        print(probe.stdout.strip()[:800])
        print("--- solver run (audit) ---")
        result = await solver.run_until_done_or_gave_up()
        print("result:", result)
        report = await solver.sandbox.exec(
            "cat /challenge/workspace/audit/findings.md 2>/dev/null || echo 'NO FINDINGS FILE'"
        )
        print("--- findings.md ---")
        print(report.stdout.strip()[:2500])
    finally:
        await solver.stop()


asyncio.run(main())

