"""Keep a solver running on 账号中心: wait for the target, run, refresh, repeat.

Usage:  .venv\\Scripts\\python.exe scripts\\acct_supervisor.py [--timeout 40] [--model cssm/deepseek-v4.1-flash]
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
CHALLENGE = "账号中心"
META = ROOT / "challenges" / CHALLENGE / "metadata.yml"
LOG = ROOT / "logs" / "acct-supervisor.log"
SOLVER_LOG = ROOT / "logs" / "acct-run.log"
HOST = "80-fb410b6d-7de5-4d52-a771-ecb3f92400e5.challenge.ctfplus.cn"
URL = f"http://{HOST}/"


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def target_alive(timeout: float = 8.0) -> bool:
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            resp = client.get(URL)
            return resp.status_code < 500
    except Exception:
        return False


def platform_token() -> str:
    text = (ROOT / ".env").read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^CTFPLUS_TOKEN=(.+)$", text, re.M)
    return match.group(1).strip() if match else ""


def restart_instance() -> str:
    token = platform_token()
    if not token:
        log("no CTFPLUS_TOKEN in .env")
        return ""
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            resp = client.post(
                "https://geek2026.play.ctfplus.cn/api/challenge/startChallenge",
                json={"id": "87"},
                headers={"Cookie": f"SessionStore={token}", "Content-Type": "application/json"},
            )
            body = resp.json()
            address = str(((body.get("data") or {}).get("address") or "")).strip()
            log(f"startChallenge -> {resp.status_code} {body.get('msg')} address={address or '-'}")
            return address
    except Exception as exc:
        log(f"startChallenge failed: {exc}")
        return ""


def run_solver(model: str, timeout_min: int) -> str:
    env = dict(os.environ)
    env.update(
        {
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "ALL_PROXY": "",
            "CONTAINER_MEMORY_LIMIT": "1g",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    cmd = [
        str(ROOT / ".venv" / "Scripts" / "python.exe"),
        "-m",
        "backend.cli",
        "--challenge",
        str(ROOT / "challenges" / CHALLENGE),
        "--models",
        model,
        "--challenge-timeout",
        str(timeout_min),
        "--no-writeup",
        "--no-submit",
    ]
    log("run: " + " ".join(cmd))
    with SOLVER_LOG.open("a", encoding="utf-8") as out:
        out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(cmd)}\n")
        out.flush()
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=out, stderr=subprocess.STDOUT)
    log(f"solver exit={proc.returncode}")
    text = SOLVER_LOG.read_text(encoding="utf-8", errors="replace")
    tail = text[-4000:]
    found = re.findall(r"FLAG FOUND:\s*(\S+)", tail)
    if found:
        log("FLAG FOUND: " + " ".join(found[-3:]))
        return found[-1]
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=40)
    parser.add_argument("--model", default="cssm/deepseek-v4.1-flash")
    args = parser.parse_args()

    log(f"supervisor start: challenge={CHALLENGE} model={args.model} budget={args.timeout}min")
    for attempt in range(1, 200):
        if not target_alive():
            log(f"target down (attempt {attempt}) - trying to restart the instance")
            restart_instance()
            time.sleep(20)
            continue
        flag = run_solver(args.model, args.timeout)
        if flag:
            log("done: " + flag)
            print("FLAG:", flag)
            return 0
        log("solver finished without a flag - checking the target and going again")
        time.sleep(10)
    log("gave up after many attempts")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
