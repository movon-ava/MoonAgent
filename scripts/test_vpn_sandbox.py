"""Manual check: the sandbox brings up the OpenVPN tunnel by itself.

Skipped when CTF_OPENVPN_CONFIG is unset (the tunnel is environment-specific).
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import Settings  # noqa: E402
from backend.sandbox import DockerSandbox, configure_vpn_from_settings  # noqa: E402


async def main() -> int:
    configure_vpn_from_settings(Settings())
    if not os.environ.get("CTF_OPENVPN_CONFIG"):
        print("SKIP — CTF_OPENVPN_CONFIG is not set (put it in .env)")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="vpn-sbx-"))
    (tmp / "metadata.yml").write_text("name: vpn-test\n", encoding="utf-8")
    sandbox = DockerSandbox(image="ctf-sandbox:latest", challenge_dir=str(tmp))
    checks: list[tuple[str, bool]] = []
    try:
        await sandbox.start()
        tun = await sandbox.exec("ip -o addr show tun0 2>&1 | head -1", timeout_s=30)
        checks.append(("tun0 exists", "tun0" in tun.stdout))
        route = await sandbox.exec("ip route show 10.0.0.0/8", timeout_s=30)
        checks.append(("10/8 route via tun0", "tun0" in route.stdout))
        health = await sandbox.exec("curl -s -m 8 http://10.0.100.58", timeout_s=40)
        checks.append(("health endpoint 200", '"status":"ok"' in health.stdout))
        print(f"tun0: {tun.stdout.strip()}")
        print(f"route: {route.stdout.strip()}")
        print(f"health: {health.stdout.strip()[:160]}")
    finally:
        await sandbox.stop()
    for name, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    return 0 if checks and all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
