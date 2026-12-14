"""System prompt builder + ChallengeMeta."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from backend.profiles import get_profile, render_profile
from backend.tools.core import IMAGE_EXTS_FOR_VISION as IMAGE_EXTS


@dataclass
class ChallengeMeta:
    name: str = "Unknown"
    category: str = ""
    value: int = 0
    description: str = ""
    tags: list[str] = field(default_factory=list)
    connection_info: str = ""
    hints: list[dict[str, Any]] = field(default_factory=list)
    solves: int = 0
    has_container: bool = False
    challenge_dir: str = ""
    locked: str = ""
    flag_count: int = 1

    @classmethod
    def from_yaml(cls, path: str | Path) -> ChallengeMeta:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls(
            name=data.get("name", "Unknown"),
            category=data.get("category", ""),
            value=data.get("value", 0),
            description=strip_provenance(data.get("description", "")),
            tags=data.get("tags", []),
            connection_info=data.get("connection_info", ""),
            hints=data.get("hints", []),
            solves=data.get("solves", 0),
            has_container=bool(data.get("has_container", False)),
            locked=str(data.get("locked") or ""),
            flag_count=int(data.get("flag_count") or 1),
            challenge_dir=str(Path(path).parent),
        )


def list_distfiles(challenge_dir: str) -> list[str]:
    dist = Path(challenge_dir) / "distfiles"
    if not dist.exists():
        return []
    return sorted(f.name for f in dist.iterdir() if f.is_file())


_PROVENANCE_MARKERS = ("题目来源", "题目出处", "题目链接", "Source:", "Official repo", "官方仓库")
_PROVENANCE_SPLIT = re.compile(r"\n\s*-{3,}\s*\n")
#: A one-line banner at the very top ("来源：DiceCTF 2025 官方题").
_PROVENANCE_BANNER = re.compile(r"^\s*来\s*源\s*[:：]\s*\S", re.MULTILINE)
#: The same clause inline at the end of a sentence ("… 来源：https://github.com/x").
_PROVENANCE_INLINE = re.compile(r"\s*来\s*源\s*[:：]\s*\S+")


def strip_provenance(description: str) -> str:
    """Drop the "where this challenge came from" block from the brief.

    The CTF2 platform appends a trailer such as::

        ---
        **题目来源**：DiceCTF 2023（作者 jyu）· 官方仓库
        [dicegang/dicectf-2023-challenges](https://github.com/...) · 许可 AGPL-3.0

    That trailer is a writeup pointer with an official repository attached, and it
    is inside the text the solver is told to solve from.  The 2026-11-19 batch
    showed the cost:``not-baby-parallelism`` recalled "DiceCTF 2023" in seven
    thinking blocks and ``winxy-pistol`` in two, each time trying to remember the
    published answer instead of deriving it.  A run must not be handed the name
    of the event its challenge came from.

    Everything before the trailer is kept verbatim; a description with no
    provenance block is returned unchanged.
    """
    text = str(description or "")
    if not text.strip():
        return text
    kept: list[str] = []
    for part in _PROVENANCE_SPLIT.split(text):
        if any(marker in part for marker in _PROVENANCE_MARKERS):
            # The trailer usually lives after the last '---'; a short banner at
            # the top ("来源：...") is the same leak, so both shapes are dropped.
            continue
        kept.append(part)
    trimmed = "\n".join(kept).strip()
    # A banner can also be the first line of an otherwise clean brief, or sit at
    # the end of a sentence: "Ubuntu 16 来源：https://github.com/…".
    cleaned: list[str] = []
    for line in trimmed.splitlines():
        if _PROVENANCE_BANNER.match(line):
            continue
        cleaned.append(_PROVENANCE_INLINE.sub("", line).rstrip())
    trimmed = "\n".join(cleaned).strip()
    return trimmed or text.strip()


DEFAULT_INSTRUCTIONS_FILE = "INSTRUCTIONS.md"


def load_instructions(path: str | Path | None = None) -> str:
    """Read the user-editable platform instructions file.

    The file holds the flag format, submission rules and any per-competition
    hints; it is injected into every solver's system prompt.
    """
    candidate = Path(path) if path else Path(DEFAULT_INSTRUCTIONS_FILE)
    try:
        if candidate.exists():
            return candidate.read_text(encoding="utf-8").strip()
    except Exception:  # noqa: BLE001 - a broken file must not crash the run
        return ""
    return ""


def _rewrite_connection_info(conn: str) -> str:
    """Replace localhost/127.0.0.1 with host.docker.internal for bridge networking."""
    if not conn:
        return conn
    conn = re.sub(r"\blocalhost\b", "host.docker.internal", conn)
    conn = re.sub(r"\b127\.0\.0\.1\b", "host.docker.internal", conn)
    return conn


def build_prompt(
    meta: ChallengeMeta,
    distfile_names: list[str],
    container_arch: str = "unknown",
    has_named_tools: bool = True,
    has_plan_tool: bool = False,
    has_code_tools: bool = False,
    has_poc_tool: bool = False,
    platform_instructions: str = "",
    flag_hint: str = "",
    think_chinese: bool = True,
    prior_notes: str = "",
    knowledge: str = "",
    skills_index: str = "",
    skills_reco: str = "",
    chains_index: str = "",
    chains_reco: str = "",
    profile: str = "ctf",
) -> str:
    """Build the system prompt.

    has_named_tools: True for Pydantic AI solver (has view_image, webhook_create, etc.
    as discrete tools). False for Claude SDK (bash-only — model should use
    steghide/exiftool/curl instead). Codex has named dynamic tools so uses True.
    profile: "ctf" (flag capture) or "pentest" (authorized red-team assessment).
    """
    conn_info = _rewrite_connection_info(meta.connection_info.strip())
    active = get_profile(profile)
    is_pentest = active.key == "pentest"

    lines: list[str] = [
        (
            "你是一名授权范围内的红队渗透测试专家（有书面授权，只打给定目标）。"
            if is_pentest
            else "你是一名资深 CTF 解题专家。"
        )
        + "请始终用简体中文思考（你的 reasoning 必须是简体中文），"
        "但 shell 命令、代码、路径、flag 字符串保持原样，不要翻译。",
        "",
        (
            "You are an authorized red-team operator. Assess the target in scope, "
            "prove impact, and retrieve the protected flag."
            if is_pentest
            else "You are an expert CTF solver. Find the real flag for the challenge below."
        ),
        "",
        "If a tool result contains a block starting with `[操作员提示 / OPERATOR HINT`,",
        "that is a live hint from the operator: treat it as authoritative and act on it immediately.",
        "",
    ]

    if conn_info:
        lines += [
            "> **FIRST ACTION REQUIRED**: Your very first tool call MUST connect to the service.",
            f"> Run: `{conn_info}` (use a heredoc or pwntools script as shown below).",
            "> Do NOT explore the sandbox filesystem first. The flag is on the service, not in the container.",
            "",
        ]

    if chains_reco:
        lines += [
            "> **先对齐解题链**: 这道题匹配到 " + chains_reco + "。",
            "> 第一个动作请调用 `use_chain(\"<上面的名字>\")` 把阶段、判据、失败分支读进来，再开始动手。",
            "> 之后严格按阶段推进：每完成一个阶段先按该阶段的「判据」自检，不满足就走「失败分支」，",
            "> 不要在同一个阶段里反复试错。",
            "",
        ]

    if skills_reco:
        lines += [
            "> **待用技能**: 这道题匹配到 " + skills_reco + "。",
            "> 先按上面的 FIRST ACTION 连上目标，看到具体产品/版本/报错之后，再 `use_skill(\"<上面的名字>\")`",
            "> 把打法读进来照着做（技能不是第一步，别用它顶掉第一次侦察）。",
            "",
        ]

    lines += [
        "## Challenge",
        f"**Name**    : {meta.name}",
        f"**Category**: {meta.category or 'Unknown'}",
        f"**Points**  : {meta.value or '?'}",
        f"**Arch**    : {container_arch}",
    ]
    if meta.tags:
        lines.append(f"**Tags**    : {', '.join(meta.tags)}")
    lines += ["", "## Description", meta.description or "_No description provided._", ""]

    if prior_notes:
        lines += [
            "## 队友之前的分析（同一道题，可能来自上一轮或另一个 solver）",
            "这些笔记是队友留下的结论与踩坑记录，可直接采信但要自己复核一遍；不要重复已经证明走不通的路线。",
            "注意：笔记里的 flag 一律是 `前缀{…}` 掩码形式，**不要**用它的形状、长度、前后缀去猜或"
            "校准当前答案；恢复明文不是任务的一部分。",
            prior_notes.strip(),
            "",
        ]

    if knowledge:
        lines += [
            "## 该方向的常用套路（经验清单，按需参考，不要盲从）",
            knowledge.strip(),
            "",
        ]

    if chains_index:
        lines += [
            "## 这个方向已有的解题链（按阶段走，每阶段先验判据）",
            "下面是已经积累下来的解题链路：阶段顺序 + 进入信号。**阶段是检查点，不是建议**——",
            "每完成一个阶段，先用该阶段的「判据」自检；不满足就按「失败分支」换路，",
            "不要在同一个阶段里反复试错。完整内容（每阶段动作/判据/失败分支）用",
            "`use_chain(\"<名字>\")` 展开。",
            "",
        ]
        if chains_reco:
            lines += [f"按题目名/方向匹配，建议先展开：{chains_reco}", ""]
        lines += [chains_index.strip(), ""]

    if skills_index:
        lines += [
            "## 可用技能（按需加载，不是第一步）",
            "下面只是索引。**连上目标、看到具体产品/版本/报错之后**，如果你判断这道题属于某个技能",
            "（fmtstr、UPX 加壳、Go 混淆、SSTI、RSA 共模、LSB 隐写……），就用 `use_skill(\"<名字>\")`",
            "把它的完整步骤、命令和脚本模板读进上下文，不要凭记忆硬试；同一技能读一次即可。",
            "",
        ]
        if skills_reco:
            lines += [f"按题目名/描述匹配，连上目标后可优先加载：{skills_reco}", ""]
        lines += [skills_index.strip(), ""]

    if has_code_tools:
        lines += [
            "## 代码审计工具（你现在审的是代码库，不是服务）",
            "`repo_map` → 先看仓库结构、语言/框架、manifest 与入口候选，别一上来就 `ls`。",
            "`search_code(pattern, path=\"src\", glob=\"*.java\")` → 找 source 入口与危险 sink，"
            "匹配标识符（`getParameter`、`executeQuery`、`Runtime.getRuntime`），不要搜整句。",
            "`read_code(path, start, end)` → 分页读，页码从 1 开始；读到的行号就是报告要引用的行号。",
            "`report_finding(...)` → 每条结论必须给 file:line + **原样复制**的代码片段；"
            "工具会去仓库核对，编造的文件名/行号/代码会被当场驳回。",
            "顺序：建图 → 列 source → 列 sink → 追数据流（被 sanitizer 挡住的分支写进已排除）→ "
            "最小 PoC 复现 → 报告。静态可疑但复现不了，标「待验证」，不要当结论。",
            "",
        ]

    if has_poc_tool:
        lines += [
            "## 已知漏洞库（`search_pocs`）",
            "指纹到**具体产品或中间件**（带版本更好）后，先查一次已知 POC：",
            "`search_pocs(\"ofbiz 18.12\")`、`search_pocs(\"CVE-2025-3248\")`、`search_pocs(\"泛微 e-office\")`。",
            "命中就照它的端点/payload 打；未命中说明是自定义或魔改版，回黑盒流程。",
            "**不要**拿它当扫描清单逐条试，也不要因为库里没有就断定无解。",
            "",
        ]

    if platform_instructions:
        lines += [
            "## Platform Rules (authoritative — overrides anything below)",
            platform_instructions.strip(),
            "",
        ]

    if conn_info:
        if re.match(r"^https?://", conn_info):
            hint = "This is a **web service**. Use `bash` with `curl`/`python3 requests`, or use `web_fetch`."
        elif conn_info.startswith("nc "):
            hint = (
                "This is a **TCP service**. Each `bash` call is a fresh process — "
                "use a heredoc to send multiple lines in one shot:\n"
                "```\n"
                f"{conn_info} <<'EOF'\ncommand1\ncommand2\nEOF\n"
                "```\n"
                "Or write a Python `socket` / `pwntools` script for stateful interaction."
            )
        else:
            hint = "Connect using the details above."
        lines += ["## Service Connection", "```", conn_info, "```", hint, ""]
    else:
        # Source-only challenge: the platform started no instance for it. Say so
        # explicitly - otherwise the model spends minutes probing DNS/ports for a
        # service that does not exist.
        lines += [
            "## Service Connection",
            "```",
            "(none - this challenge has no remote service)",
            "```",
            "**There is no target and no port to scan.** Work only from the attached "
            "files: read them, disassemble them, or run them locally inside the sandbox. "
            "Do not scan ports, do not probe DNS, and do not wait for an instance.",
            "",
        ]

    if distfile_names:
        lines.append("## Attached Files")
        for name in distfile_names:
            ext = Path(name).suffix.lower()
            is_img = ext in IMAGE_EXTS
            if is_img and has_named_tools:
                suffix = "  <- **IMAGE: call `view_image` immediately** (fix magic bytes first if corrupt)"
            elif is_img:
                suffix = "  <- **IMAGE: use `exiftool`, `steghide`, `zsteg`, `strings` via bash**"
            else:
                suffix = ""
            lines.append(f"- `/challenge/distfiles/{name}`{suffix}")
        lines.append("")

    visible_hints = [h for h in meta.hints if h.get("content")]
    if visible_hints:
        lines.append("## Hints")
        for h in visible_hints:
            lines.append(f"- {h['content']}")
        lines.append("")

    # Tool facts below are probed in the running image, not assumed: pyghidra is
    # importable but the Ghidra core is NOT installed here, so open_program()
    # raises ValueError(GHIDRA_INSTALL_DIR) -- an earlier prompt claimed the
    # opposite and 34 traces spent steps discovering it (2026-11-19).
    cat_lower = (meta.category or "").lower()
    if cat_lower in ("reverse", "reversing", "re", "pwn", "binary", "misc", ""):
        lines += [
            "## Binary Analysis",
            "The sandbox is x86_64: run the challenge binary directly (`file ./bin` first).",
            "**Exec gate — try it before concluding anything static:** `file` + `readelf -h`",
            "pick the tool, they are not a verdict. `chmod +x bin && ./bin` (10-30s timeout) is",
            "what settles \"can this run\"; `Permission denied` means fix the mode bit, not the",
            "architecture. Only a real `Exec format error` / missing loader justifies `qemu-<arch>`.",
            "Static: `objdump -d -M intel`, `readelf -a`, `nm -C`, `strings -n 6`,",
            "`r2` (radare2 6.2.5: `aaa`, `afl`, `pdf`, `pdc` — **no r2ghidra, `pdg` fails**).",
            "Dynamic: `gdb`, `strace`, `ltrace`, `checksec --file=bin`.",
            "Python: `angr` 9.2, `capstone`, `z3`, `unicorn` are importable.",
            "**Do not** try `pyghidra.open_program(...)`: the package exists but Ghidra",
            "itself is not installed, so every call dies with `GHIDRA_INSTALL_DIR`.",
            "",
        ]

    if cat_lower == "pwn":
        # The measured pwn failure is not "no idea", it is starting to build a
        # payload before knowing what protects the binary. Six facts first.
        lines += [
            "## pwn 先填卡片（六项，缺一项就先补）",
            "1. **ARCH**：`file` + `readelf -h`（32/64、大小端、static/dynamic）",
            "2. **MITIGATION**：`checksec --file=` 或 `readelf -l/-d`（canary / NX / PIE / RELRO）",
            "3. **DYNAMIC**：本地试跑，确认 fork/socket/stdin、地址是否每次变（ASLR）",
            "4. **LIBC**：`ldd`、`readelf -s | grep GLIBC`，题目是否给了 `libc.so.6`",
            "5. **INPUT**：输入点（argv/stdin/socket）、长度上限、是否有循环/多次读",
            "6. **RUNNABLE**：本地能不能跑；缺 32 位库或 glibc 不符时怎么跑",
            "把六项各带一行命令输出写进 plan 的 EVIDENCE。六项齐了再开始构造 payload——"
            "先猜偏移再回头补保护信息，是这类题最常见的返工。",
            "",
        ]

    if has_named_tools:
        image_hint = "**Images: call `view_image` FIRST, before any other analysis.**"
        web_hint = (
            "Web: 先看附件里的源码/配置/注释/备份与 robots.txt，再谈扫描；"
            "不要用目录爆破或全端口扫描开局；fuzz 参数、看 JS 源码、cookie。"
            "For XSS/SSRF: use `webhook_create`."
        )
        submit_hint = "**Verify every candidate with `submit_flag`** before reporting."
    else:
        image_hint = "**Images: use `exiftool`, `steghide`, `zsteg`, `strings`, `xxd` via bash.**"
        web_hint = (
            "Web: 先看附件里的源码/配置/注释/备份与 robots.txt，再谈扫描；"
            "不要用目录爆破或全端口扫描开局；fuzz 参数、看 JS 源码、cookie。"
            "For XSS/SSRF: use `curl` to webhook.site."
        )
        submit_hint = "**Verify every candidate with `submit_flag '<flag>'`** (bash command) before reporting."

    lines += [
        "",
        *render_profile(active.key, has_plan_tool=has_plan_tool),
        "## Instructions",
        "**Use tools immediately. Do not describe — execute.**",
        "",
        "1. " + ("Connect to the service now." if conn_info else "Inspect distfiles now."),
        "2. Keep using tools until you have the flag.",
        "3. **Be creative and thorough** — try the obvious path, then explore further:",
        "   - Hidden files, env vars, backup files, HTTP headers, error messages, timing, encoding tricks.",
        f"   - {image_hint}",
        f"   - {web_hint}",
        (
            "   - Crypto: identify algorithm, weak keys, nonce reuse, padding oracles. "
            "For RSA: use `RsaCtfTool`, sage ECM, or `cado-nfs`."
        ),
        "   - Pwn: `stty raw -echo` before launching vulnerable binaries over nc.",
        '4. **Ignore placeholder flags** — `CTF{flag}`, `CTF{placeholder}` are not real flags.',
        f"5. {submit_hint}",
        *([f"   - {flag_hint}"] if flag_hint else []),
        "6. Once CORRECT: output `FLAG: <value>` on its own line.",
        "7. Do not guess. Do not ask. Cover maximum surface area.",
        "8. **只连题面给出的主机与端口**；题目环境之外的地址（含网段扫描、外部站点）一律不碰。",
        "9. **拿到 flag 立刻 `submit_flag`**，不要先写总结，也不要顺手扩大战果。",
        (
            "8. **Verify before you brute-force.** Build one small case you can judge "
            "(known input → expected output, or dump the real intermediate value with a patched print) "
            "and confirm your model of the check is right. If a million-scale search finds nothing, "
            "go back and re-examine the assumption (argument order, branch, variant) "
            "instead of adding more dimensions."
        ),
        "",
        *(
            [
                "## 计划 / WORKING PLAN",
                "用 `update_plan` 维护四件事：**假设**（同一时刻只允许一个）、**已排除**（试过且无效的路）、"
                "**证据**（亲眼看到的字面事实：路径、字节、响应头、报错原文）、**TODO**（最多 7 条）。",
                "换思路时更新假设；确认一条路死了立刻 `rule_out` 它；学到硬事实时写进 `evidence`。"
                "每 5 次工具调用你的计划会回显在观测里——**动手前先读 RULED OUT，不要重试已排除的路**。",
                "",
            ]
            if has_plan_tool
            else []
        ),
    ]
    if think_chinese:
        lines += [
            "## 思考语言 / Thinking language",
            "REMINDER: think in Simplified Chinese only (reasoning_content 必须是简体中文).",
            "Commands, code and flags stay in their original form.",
        ]

    return "\n".join(lines)
