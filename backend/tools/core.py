"""SDK-agnostic tool logic — pure async functions, no Pydantic AI types."""

import itertools
import json
import logging
import os
import shlex
from pathlib import Path
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

# One tool result must stay cheap: long decompile/log dumps otherwise get
# re-read (and re-billed) on every turn. The reference implementation budgets
# 16 KiB; keep the same default, overridable for special cases.
MAX_OUTPUT = int(os.environ.get("CTF_TOOL_OUTPUT_CHARS", "16000") or 16000)

# Rotating spill slots for over-long results (bounded disk, always the newest
# four runs are readable).
_SPILL_SLOTS = 4
_spill_seq = itertools.count(1)


async def _spill_output(sandbox, text: str) -> str:
    """Write an over-long tool result into the workspace; return its path.

    The model needs the *whole* output (grep for a token, `tail` a traceback),
    but replaying it through the context is wasteful. The observation keeps
    both ends and points here instead.
    """
    path = f"/challenge/workspace/.tool-output/out-{next(_spill_seq) % _SPILL_SLOTS}.txt"
    try:
        if not getattr(sandbox, "_tool_output_dir_ready", False):
            await sandbox.exec("mkdir -p /challenge/workspace/.tool-output")
            try:
                sandbox._tool_output_dir_ready = True  # noqa: SLF001 - cheap cache flag
            except Exception:  # noqa: BLE001 - slots/frozen sandboxes may forbid attrs
                logger.debug("could not cache the spill dir flag", exc_info=True)
        await sandbox.write_file(path, text)
        return path
    except Exception:  # noqa: BLE001 - spilling is best-effort, never fatal
        logger.debug("could not spill tool output", exc_info=True)
        return ""


def _truncate(text: str, limit: int = MAX_OUTPUT, spill: str = "") -> str:
    """Keep both ends of an over-long tool result.

    Errors, the final row of a table and the payload of an exploit all live at
    the END of a command's output. Keeping only the first 200 lines silently
    threw that away, so the model had to re-run the same command with `| tail`
    (one wasted turn per long output). Keep ~60% head + ~35% tail, and point at
    the spilled full text so it can be grepped without replaying it.
    """
    if len(text) <= limit:
        return text
    head_n, tail_n = int(limit * 0.60), int(limit * 0.35)
    head, tail = text[:head_n], text[-tail_n:]
    omitted = len(text) - head_n - tail_n
    lines = text.count("\n") + 1
    note = (
        f"\n... [truncated — {len(text)} total chars, {lines} lines; "
        f"{omitted} chars in the middle omitted, head+tail shown]"
    )
    if spill:
        note += f"\n... [full output: {spill} — read_file it, or head/tail/grep it]"
    return f"{head}\n{note}\n{tail}"


async def do_bash(sandbox, command: str, timeout_seconds: int = 120) -> str:
    # Reference-agent behaviour: default 120s so long decompiles/compiles finish,
    # but never let a runaway command pin a solver for an hour.
    timeout_seconds = max(1, min(int(timeout_seconds or 120), 3600))
    result = await sandbox.exec(command, timeout_s=timeout_seconds)
    parts: list[str] = []
    if result.stdout:
        parts.append(result.stdout)
    if result.stderr:
        parts.append(f"[stderr]\n{result.stderr}")
    if result.exit_code != 0:
        parts.append(f"[exit {result.exit_code}]")
    out = "\n".join(parts).strip() or "(no output)"
    if len(out) <= MAX_OUTPUT:
        return out
    return _truncate(out, spill=await _spill_output(sandbox, out))


async def do_read_file(sandbox, path: str) -> str:
    try:
        data = await sandbox.read_file(path)
    except Exception as e:
        return f"Error reading file: {e}"

    if isinstance(data, bytes):
        sample = data[:4096]
        non_text = sum(
            1
            for b in sample
            if b == 0 or (b < 9 and b not in (7, 8)) or (9 < b < 13) or (13 < b < 32 and b != 27)
        )
        if len(sample) > 0 and non_text / len(sample) > 0.05:
            return (
                f"Binary file ({len(data)} bytes) — use bash to inspect it:\n"
                f"  file {path}\n"
                f"  xxd {path} | head -40\n"
                f"  strings {path}\n"
                f"  exiftool {path}\n"
                f"  binwalk {path}"
            )
        # The file itself is readable with head/tail/grep, so the pointer is
        # just its own path — no second copy in .tool-output.
        return _truncate(data.decode("utf-8", errors="replace"), spill=path)

    return _truncate(data, spill=path) if isinstance(data, str) else data


async def do_write_file(sandbox, path: str, content: str) -> str:
    try:
        await sandbox.write_file(path, content)
        return f"Written {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error writing file: {e}"


async def do_list_files(sandbox, path: str = "/challenge/distfiles") -> str:
    result = await sandbox.exec(f"ls -la {shlex.quote(path)}")
    out = result.stdout.strip()
    if result.exit_code != 0:
        return result.stderr.strip() or f"Error listing {path}"
    return out or f"{path} is empty."


async def do_submit_flag(ctfd, challenge_name: str, flag: str) -> tuple[str, bool]:
    """Submit a flag. Returns (display_message, is_confirmed)."""
    flag = flag.strip()
    if not flag:
        return "Empty flag — nothing to submit.", False

    try:
        result = await ctfd.submit_flag(challenge_name, flag)
        is_confirmed = result.status in ("correct", "already_solved")
        return result.display, is_confirmed
    except Exception as e:  # noqa: BLE001 - transport errors must not read as "wrong flag"
        # A model that reads "INCORRECT" here throws away a correct answer; say
        # explicitly that the judge never saw it.
        return (
            f"UNGRADED — 提交通道出错，本题答案**没有被判定**（不是答案错误，别改答案，"
            f"稍后重试即可）：{e}",
            False,
        )


def _is_internal_url(url: str) -> bool:
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return True
    if host.startswith("169.254.") or host.startswith("10.") or host.startswith("192.168."):
        return True
    if host.startswith("172."):
        try:
            second_octet = int(host.split(".")[1])
            if 16 <= second_octet <= 31:
                return True
        except (ValueError, IndexError):
            logger.debug("suppressed exception", exc_info=True)
    return False


# Training rule: knowledge lookups are fine, writeups are not. Block the URL
# shapes that carry solutions (CTFtime writeups, "writeup" paths/queries,
# LazyCTF-style aggregators, GitHub code search for solutions).
_FORBIDDEN_PATH_TOKENS = (
    "writeup", "write-up", "write_up", "walkthrough", "题解", "wp/", "/wp-",
    "ctf-writeup", "ctf_writeup", "solution-ctf",
)
_FORBIDDEN_HOSTS = ("ctftime.org",)
_FORBIDDEN_HOST_ALLOW = ("localhost", "127.0.0.1", "host.docker.internal")


def _is_forbidden_lookup(url: str) -> bool:
    """True when the URL looks like a writeup (solutions are off-limits)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.netloc or "").lower()
    if any(host.startswith(a) or a in host for a in _FORBIDDEN_HOST_ALLOW):
        return False
    # Decode percent-escapes first: "%E9%A2%98%E8%A7%A3" is 题解, which counts as a writeup.
    from urllib.parse import unquote

    path = unquote((parsed.path or "") + "?" + (parsed.query or "")).lower()
    if any(token in host for token in _FORBIDDEN_HOSTS):
        # ctftime home/events pages are fine, writeups are not
        return "writeup" in path or "write-up" in path or path in ("", "/", "/?")
    if any(token in path for token in _FORBIDDEN_PATH_TOKENS):
        return True
    return host.endswith("github.com") and "/search" in path and "ctf" in path


_FORBIDDEN_MESSAGE = (
    "BLOCKED by the training rules: this URL looks like a writeup. "
    "Writeups,题解 and solution repos are off-limits. "
    "Research is allowed: documentation, algorithm/API references, RFCs, "
    "language docs, CyberChef/dcode pages, hash lookup APIs. "
    "Search for the technique, never for this challenge's solution, and write "
    "what you learned with remember() so the next round can reuse it."
)


async def do_web_fetch(url: str, method: str = "GET", body: str = "") -> str:
    if _is_internal_url(url):
        return "Fetch error: access to internal/private networks is blocked."
    if _is_forbidden_lookup(url):
        return _FORBIDDEN_MESSAGE
    try:
        # verify=False: CTF challenge services often use self-signed certs
        async with httpx.AsyncClient(verify=False, timeout=30.0) as client:
            resp = await client.request(
                method,
                url,
                content=body or None,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            text = resp.text
            prefix = f"HTTP {resp.status_code} {resp.reason_phrase}\n{'─' * 40}\n"
            if len(text) > 20_000:
                text = text[:20_000] + f"\n... [truncated, total {len(resp.text)} bytes]"
            return prefix + text
    except Exception as e:
        return f"Fetch error: {e}"


async def do_webhook_create() -> str:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post("https://webhook.site/token")
            if resp.status_code != 200:
                return f"webhook.site error: HTTP {resp.status_code}"
            data = resp.json()
            return json.dumps({"uuid": data["uuid"], "url": f"https://webhook.site/{data['uuid']}"})
    except Exception as e:
        return f"webhook_create error: {e}"


async def do_webhook_get_requests(uuid: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"https://webhook.site/token/{uuid}/requests")
            if resp.status_code != 200:
                return f"webhook.site error: HTTP {resp.status_code}"
            data = resp.json()
            if not data.get("data"):
                return "No requests received yet."
            out = json.dumps(data["data"], indent=2)
            return out[:8000] if len(out) > 8000 else out
    except Exception as e:
        return f"webhook_get_requests error: {e}"


async def do_check_findings(message_bus, model_spec: str) -> str:
    """Get unread findings from sibling solvers."""
    if not message_bus:
        return "No message bus available."
    findings = await message_bus.check(model_spec)
    if not findings:
        return "No new findings from other agents."
    return message_bus.format_unread(findings)


# Image constants (shared with vision wrapper)
IMAGE_EXTS_FOR_VISION: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".webp": "image/webp",
}

IMAGE_MAGIC: dict[str, list[int]] = {
    "image/png": [0x89, 0x50, 0x4E, 0x47],
    "image/jpeg": [0xFF, 0xD8, 0xFF],
    "image/gif": [0x47, 0x49, 0x46],
    "image/bmp": [0x42, 0x4D],
    "image/webp": [0x52, 0x49, 0x46, 0x46],
}

MAX_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MB


def _has_valid_magic(data: bytes, mime_type: str) -> bool:
    magic = IMAGE_MAGIC.get(mime_type)
    if not magic:
        return True
    return all(i < len(data) and data[i] == b for i, b in enumerate(magic))


_VISION_SAFE_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def _normalise_image(data: bytes, mime_type: str) -> tuple[bytes, str] | str:
    """Re-encode anything the vision API may reject into a clean PNG/JPEG."""
    import io as _io

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - pillow ships with the project
        return (data, mime_type)

    try:
        img = Image.open(_io.BytesIO(data))
        img.load()
    except Exception:
        return "Cannot decode image data (corrupted?). Convert it to PNG in the sandbox first."

    if mime_type in _VISION_SAFE_MIME and img.format and img.format.lower() in {"PNG", "JPEG", "WEBP", "GIF"}:
        return (data, mime_type)

    buf = _io.BytesIO()
    try:
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        img.save(buf, format="PNG")
    except Exception:
        return "Cannot convert this image to PNG; convert it in the sandbox and retry."
    return (buf.getvalue(), "image/png")


async def do_view_image(sandbox, filename: str, use_vision: bool) -> tuple[bytes, str] | str:
    """Returns (image_bytes, media_type) on success, or error string."""
    # Strip leading path if model passes full container path
    basename = Path(filename).name
    ext = Path(basename).suffix.lower()
    mime_type = IMAGE_EXTS_FOR_VISION.get(ext)
    if not mime_type:
        return f"Not a supported image type: {filename}"

    if not use_vision:
        return "Vision not available for this model. Use bash tools (steghide, zsteg, exiftool, strings) instead."

    # Try the filename as-is first (if it's an absolute path), then search standard dirs
    search_paths = []
    if filename.startswith("/"):
        search_paths.append(filename)
    search_paths.extend([f"/challenge/distfiles/{basename}", f"/challenge/workspace/{basename}"])

    for path in search_paths:
        try:
            data = await sandbox.read_file_bytes(path)
            if not _has_valid_magic(data, mime_type):
                return (
                    "Cannot load image: file appears invalid or corrupted. "
                    "Fix the magic bytes in the sandbox first, save to /challenge/workspace/, "
                    "then call view_image again."
                )
            fixed = _normalise_image(data, mime_type)
            if isinstance(fixed, str):
                return fixed
            data, mime_type = fixed
            if len(data) > MAX_IMAGE_BYTES:
                return (
                    f"Image too large for vision ({len(data) / 1024 / 1024:.1f} MB > 4 MB limit). "
                    "Use bash tools (steghide, zsteg, binwalk, exiftool, strings, xxd) instead."
                )
            return (data, mime_type)
        except Exception:
            continue

    return f"File not found: {filename} (searched: {', '.join(search_paths)})"
