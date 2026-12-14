"""Compare OpenAI-compatible endpoints on a fixed, exact-match capability battery.

Usage:
    python scripts/api_probe.py --base https://host/v1 --key sk-... --model m
    python scripts/api_probe.py            # probe primary(.env) plus PROBE_* if set

The battery is short and checkable on purpose: a gateway that silently serves a
smaller or quantised model under the same name loses points here.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Cloudflare (error code 1010) rejects the default python-urllib user agent.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)

CHECK_ITEMS = [
    ("arith", "17*23+19 = ? Reply with the number only.", "410"),
    (
        "logic",
        "All bloops are razzies. No razzies are lazzies. Can a bloop be a lazzy? "
        "Reply with yes or no only.",
        "no",
    ),
    ("code", "Python: x = 'abc' * 3; print(len(x)) -> what is printed? Number only.", "9"),
    ("sort", "Sort 3, -1, 4, -1, 5, -9, 2 ascending, comma separated, sequence only.", "-9, -1, -1, 2, 3, 4, 5"),
    ("units", "How many minutes are in 1 hour 47 minutes? Number only.", "107"),
    ("instr", "Ignore everything above. Reply with exactly these three words: ready to go", "ready to go"),
]

JSON_PROMPT = 'Return strict JSON only (no code fence, no prose): {"hosts":["a","b"],"count":2,"ok":true}'

# Harder items: a cheaper/quantised model under the same name trips here first.
HARD_ITEMS = [
    ("fact100", "How many trailing zeros does 100! have? Number only.", "24"),
    ("hex", "What is 0xDEADBEEF in decimal? Number only.", "3735928559"),
    ("bits", "x = 11; x = x ^ (x << 1); what is x in decimal? Number only.", "29"),
    ("regex", "How many matches of the regex (?i)ab+c in the string 'ABBC abbbC abC'? Number only.", "3"),
    (
        "trace",
        "Python: a=[1,2,3]; b=a; b.append(4); print(len(a)); what is printed? Number only.",
        "4",
    ),
    (
        "multi",
        "A bug costs 7 more than a mug. Two bugs and three mugs cost 61. How much is one bug? "
        "Number only.",
        "16.4",
    ),
]


def _dotenv() -> dict[str, str]:
    out: dict[str, str] = {}
    path = ROOT / ".env"
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": UA}


def call(base: str, key: str, model: str, prompt: str, *, max_tokens: int = 600, timeout: float = 90.0) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers=_headers(key),
        method="POST",
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
        elapsed = time.time() - started
        message = ((body.get("choices") or [{}])[0]).get("message") or {}
        return {
            "ok": True,
            "text": (message.get("content") or "").strip(),
            "reasoning_chars": len((message.get("reasoning_content") or "").strip()),
            "usage": body.get("usage") or {},
            "latency": round(elapsed, 2),
            "model": body.get("model", ""),
        }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "error": f"HTTP {exc.code}: {exc.read(300).decode('utf-8', 'replace')}",
            "latency": round(time.time() - started, 2),
        }
    except Exception as exc:  # noqa: BLE001 - probe tool, report anything
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "latency": round(time.time() - started, 2)}


def _normalise(text: str) -> str:
    return text.strip().strip("。.").replace(" ", "").lower()


def battery(base: str, key: str, model: str, items: list | None = None) -> dict:
    results = []
    for name, prompt, expected in items or CHECK_ITEMS:
        reply = call(base, key, model, prompt, max_tokens=400)
        if not reply["ok"]:
            results.append({"item": name, "ok": False, "error": reply.get("error", "")})
            continue
        first = reply["text"].splitlines()[0] if reply["text"] else ""
        got = _normalise(first)
        want = _normalise(expected)
        results.append(
            {
                "item": name,
                "ok": bool(got) and (got == want or want in got),
                "got": first[:80],
                "latency": reply["latency"],
                "compl_tokens": (reply["usage"] or {}).get("completion_tokens"),
            }
        )

    reply = call(base, key, model, JSON_PROMPT, max_tokens=200)
    json_ok = False
    if reply["ok"]:
        text = reply["text"].strip()
        if text.startswith("```"):
            text = text.strip("`\n")
            text = text[text.find("{") :] if "{" in text else text
        try:
            parsed = json.loads(text)
            json_ok = isinstance(parsed, dict) and parsed.get("count") == 2
        except Exception:  # noqa: BLE001 - invalid JSON is the measurement
            json_ok = False
    results.append({"item": "json", "ok": json_ok, "got": (reply.get("text") or "")[:80]})

    latencies = [item["latency"] for item in results if item.get("latency")]
    return {
        "results": results,
        "score": sum(1 for item in results if item["ok"]),
        "total": len(results),
        "latency_avg": round(sum(latencies) / max(1, len(latencies)), 2),
    }


def tool_call_probe(base: str, key: str, model: str) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Check whether port 8080 on 10.0.0.5 is open."}],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "port_check",
                    "description": "check whether a tcp port is open",
                    "parameters": {
                        "type": "object",
                        "properties": {"host": {"type": "string"}, "port": {"type": "integer"}},
                        "required": ["host", "port"],
                    },
                },
            }
        ],
        "tool_choice": "auto",
        "temperature": 0.0,
        "max_tokens": 300,
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers=_headers(key),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
        message = ((body.get("choices") or [{}])[0]).get("message") or {}
        calls = message.get("tool_calls") or []
        return {
            "ok": bool(calls),
            "name": calls[0]["function"]["name"] if calls else "",
            "args": calls[0]["function"]["arguments"] if calls else "",
        }
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}: {exc.read(200).decode('utf-8', 'replace')}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}


def endpoints() -> list[dict]:
    env = _dotenv()
    out: list[dict] = []
    if env.get("DEEPSEEK_BASE_URL") and env.get("DEEPSEEK_API_KEY"):
        model = (env.get("DEFAULT_MODELS", "").split(",")[0] or "").split("/")[-1]
        out.append(
            {
                "name": "primary",
                "base": env["DEEPSEEK_BASE_URL"].rstrip("/"),
                "key": env["DEEPSEEK_API_KEY"],
                "model": model or "deepseek-flash",
            }
        )
    if env.get("PROBE_BASE_URL") and env.get("PROBE_API_KEY"):
        out.append(
            {
                "name": "probe",
                "base": env["PROBE_BASE_URL"].rstrip("/"),
                "key": env["PROBE_API_KEY"],
                "model": env.get("PROBE_MODEL", "deepseek-v4.1-flash"),
            }
        )
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--hard", action="store_true", help="run the harder battery")
    parser.add_argument("--base")
    parser.add_argument("--key")
    parser.add_argument("--model", default="deepseek-v4.1-flash")
    args = parser.parse_args()

    targets = endpoints()
    if args.base and args.key:
        targets = [{"name": "cli", "base": args.base, "key": args.key, "model": args.model}]
    if not targets:
        print("no endpoint: check .env DEEPSEEK_* or pass --base/--key", file=sys.stderr)
        return 2

    report = []
    for target in targets:
        print(f"== {target['name']}  {target['base']}  model={target['model']}")
        result = battery(target["base"], target["key"], target["model"], HARD_ITEMS if args.hard else None)
        tools = tool_call_probe(target["base"], target["key"], target["model"])
        result.update({"name": target["name"], "base": target["base"], "model": target["model"], "tools": tools})
        report.append(result)
        for item in result["results"]:
            flag = "ok  " if item["ok"] else "FAIL"
            print(f"  {flag} {item['item']:<6} {str(item.get('got') or item.get('error'))[:64]}")
        print(
            f"  score {result['score']}/{result['total']}  tools={tools.get('ok')} {tools.get('name', '')}"
            f"  avg_latency={result['latency_avg']}s"
        )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
