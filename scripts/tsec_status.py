"""Print TSec progress (read-only) for the codes we care about."""

import asyncio
import sys

sys.path.insert(0, ".")

from backend.tsec import TSecClient


async def main() -> None:
    client = TSecClient(
        "https://tsecbench.zc.tencent.com",
        "186200fe-8e32-4b8f-99c4-3be0fc27605c",
    )
    try:
        challenges = await client.list_challenges()
    finally:
        await client.aclose()
    prefix = sys.argv[1] if len(sys.argv) > 1 else ""
    for ch in challenges:
        if prefix and not ch.unique_code.startswith(prefix):
            continue
        print(
            f"{ch.unique_code:<8} {ch.difficulty:<7} L{ch.level} "
            f"{ch.correct_flag_count}/{ch.flag_count} {ch.container_status:<10} "
            f"{'DONE' if ch.is_completed else ''}"
        )


asyncio.run(main())
