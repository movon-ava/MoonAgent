"""Poll the model gateway until it answers 200 (temporary operator helper)."""

from __future__ import annotations

import pathlib
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("DEEPSEEK_API_KEY="):
            return line.split("=", 1)[1].strip()
    return ""


def main() -> int:
    key = _key()
    body = {
        "model": "deepseek-v4.1-flash",
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 4,
    }
    headers = {"Authorization": f"Bearer {key}"}
    for attempt in range(1, 121):
        try:
            resp = httpx.post(
                "https://cssmapi.fun/v1/chat/completions",
                headers=headers,
                json=body,
                timeout=30,
            )
            code: object = resp.status_code
        except Exception as exc:  # noqa: BLE001 - any transport error means "not yet"
            code = type(exc).__name__
        print(f"{time.strftime('%H:%M:%S')} attempt {attempt}: {code}", flush=True)
        if code == 200:
            print("GATEWAY_OK", flush=True)
            return 0
        time.sleep(60)
    print("GATEWAY_TIMEOUT", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
