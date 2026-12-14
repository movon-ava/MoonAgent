"""等语雀限流窗口过去后再发布：先快速探测，通了才做写操作。"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

import train_digest as td  # noqa: E402
import yuque_publish as yp  # noqa: E402


def probe(repo: str, token: str) -> int:
    req = urllib.request.Request(
        f"https://www.yuque.com/api/v2/repos/{repo}/docs",
        headers={"X-Auth-Token": token, "User-Agent": "ctf-agent"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return 0


def main() -> int:
    token, repo = td._env("YUQUE_TOKEN"), td._env("YUQUE_REPO")
    # 60s 的探测本身可能就是在续命限流窗口：改成 10 分钟一次，最多等 3 小时。
    for _ in range(1, 61):  # 最多等 3 小时
        status = probe(repo, token)
        print(f"[{time.strftime('%H:%M:%S')}] 探测 {status}", flush=True)
        if status == 200:
            break
        time.sleep(600)
    else:
        print("限流三小时没解除，先放弃", flush=True)
        return 1

    client = yp.Yuque(token, repo)
    yp.pending = yp.build_docs(repo)
    yp.push(client)
    print("发布完成", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
