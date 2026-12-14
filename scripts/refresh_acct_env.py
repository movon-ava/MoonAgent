"""Refresh the CTF+ instance for 账号中心 and point the local metadata at it."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import Settings  # noqa: E402
from backend.platform import make_platform  # noqa: E402

TARGET = "账号中心"
META = Path(__file__).resolve().parent.parent / "challenges" / TARGET / "metadata.yml"


async def main() -> int:
    settings = Settings()
    platform = await make_platform(settings)
    try:
        challenges = await platform.fetch_all_challenges()
        entry = next((c for c in challenges if c.get("name") == TARGET), None)
        if not entry:
            print(f"challenge {TARGET} not found on the platform")
            return 1
        address = await platform.ensure_env(TARGET)
        print("address:", address)
    finally:
        close = getattr(platform, "close", None)
        if close:
            await close()

    addr = address.strip()
    addr = re.sub(r"^https?://", "", addr)
    meta = META.read_text(encoding="utf-8")
    block = f"'target: {addr}\n\n  - url: {addr}'"
    if "connection_info:" in meta:
        meta = re.sub(r"connection_info: .*?(?=\ntags:)", f"connection_info: {block}", meta, flags=re.S)
    else:
        meta = meta.replace("tags:", f"connection_info: {block}\ntags:", 1)
    META.write_text(meta, encoding="utf-8")
    print(meta)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
