"""Collect every TSecBench leaderboard entry we can see.

The web app talks to a plain JSON API that needs no auth, so we page through it
with curl (python's urllib keeps failing with WinError 10048 on this host):

    GET /api/v1/benchmark-sets?scope=leaderboard
    GET /api/v1/leaderboard?set_id=<id>&board=official&page=N&page_size=100

For each set we try the boards we know about and keep whatever comes back.  The
result lands in logs/tsec-leaderboard.json plus a flattened CSV-ish table on
stdout, because the leaderboard only exposes name / org / model / score — the
"ideas" have to come from the detail endpoints and public repos afterwards.

Usage:
    python scripts/tsb_collect.py [--out logs/tsec-leaderboard.json]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

BASE = "https://tsecbench.zc.tencent.com"
BOARDS = ("official", "open")
PAGE_SIZE = 100
MAX_PAGES = 20


def get_json(path: str) -> dict | list | None:
    """Fetch one JSON document; curl is the transport because urllib breaks here.

    The host's WinINET proxy (127.0.0.1:7890) is flaky for this site, so curl is
    pinned to direct with --noproxy, and transient failures are retried: the API
    is cheap but a dropped connection used to silently drop a whole board.
    """
    url = BASE + path
    for attempt in range(3):
        proc = subprocess.run(
            [
                "curl", "-s", "-m", "30", "--noproxy", "*",
                "--retry", "2", "--retry-all-errors",
                "-H", "User-Agent: Mozilla/5.0", "-H", "Accept: application/json", url,
            ],
            capture_output=True,
        )
        body = proc.stdout.decode("utf-8", "replace").strip()
        if body.startswith(("{", "[")):
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                pass
        time.sleep(1.5 * (attempt + 1))
    return None


def sets() -> list[dict]:
    data = get_json("/api/v1/benchmark-sets?scope=leaderboard")
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id")]


def board(set_id: str, kind: str) -> dict | None:
    """Page through one board; returns the first page shape with all entries merged."""
    merged: dict | None = None
    seen = 0
    for page in range(1, MAX_PAGES + 1):
        data = get_json(
            f"/api/v1/leaderboard?set_id={set_id}&board={kind}&page={page}&page_size={PAGE_SIZE}",
        )
        if not isinstance(data, dict):
            break
        entries = data.get("entries") or []
        if merged is None:
            merged = {key: value for key, value in data.items() if key != "entries"}
            merged["entries"] = []
        merged["entries"].extend(entries)
        seen += len(entries)
        total = int(data.get("total") or 0)
        if not entries or (total and seen >= total) or len(entries) < PAGE_SIZE:
            break
    return merged


def insights(set_id: str) -> dict[str, dict]:
    """Per-agent token spend for one set (the leaderboard itself never shows it)."""
    data = get_json(f"/api/v1/insights/performance?set_id={set_id}&evaluation_type=agent")
    points = data.get("points") if isinstance(data, dict) else None
    if not isinstance(points, list):
        return {}
    return {str(point.get("run_id")): point for point in points if isinstance(point, dict)}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="logs/tsec-leaderboard.json")
    args = parser.parse_args()

    catalogue = sets()
    print(f"sets: {len(catalogue)}")
    collected: dict[str, dict] = {}
    rows: list[dict] = []
    for item in catalogue:
        set_id = str(item["id"])
        name = item.get("name") or set_id
        stats = insights(set_id)
        for kind in BOARDS:
            data = board(set_id, kind)
            if not data or not data.get("entries"):
                continue
            collected[f"{set_id}:{kind}"] = {"set": item, "board": data}
            for entry in data["entries"]:
                extra = stats.get(str(entry.get("run_id")), {})
                rows.append(
                    {
                        "set_id": set_id,
                        "set_name": name,
                        "board": kind,
                        "rank": entry.get("rank"),
                        "agent": entry.get("agent_tag"),
                        "user": entry.get("username"),
                        "org": entry.get("org") or entry.get("team_name"),
                        "model": ",".join(entry.get("base_model") or []),
                        "score": entry.get("final_score"),
                        "percent": entry.get("score_percent"),
                        "flags": entry.get("final_flags"),
                        "elapsed_s": entry.get("elapsed_seconds"),
                        "tokens": extra.get("total_tokens"),
                        "samples": extra.get("sample_count"),
                        "harness": extra.get("harness_name"),
                        "run_id": entry.get("run_id"),
                        "created": (entry.get("created_at") or "")[:10],
                    },
                )
            print(f"  {name} [{kind}] -> {len(data['entries'])} entries")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(collected, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\ntotal rows: {len(rows)} -> {out}")
    rows.sort(key=lambda r: (r["set_id"], r["board"], int(r["rank"] or 0)))
    for row in rows[:80]:
        tokens = row["tokens"]
        per_flag = ""
        if tokens and row["flags"]:
            try:
                per_flag = f"{float(tokens) / float(row['flags']) / 1e6:6.1f}M/f"
            except (TypeError, ValueError, ZeroDivisionError):
                per_flag = ""
        print(
            f"{row['set_name'][:16]:<16} {str(row['rank']):>3} {(row['agent'] or '')[:22]:<22} "
            f"{str(row['score']):>6} {str(row['flags']):>4} {per_flag:>9} "
            f"{(row['model'] or '')[:22]:<22} {(row['org'] or '')[:16]}",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
