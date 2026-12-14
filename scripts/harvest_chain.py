"""Turn one solver trace into a draft chain you can finish by hand.

    uv run python scripts/harvest_chain.py logs/trace-RE6-....jsonl
    uv run python scripts/harvest_chain.py --latest 3 --status solved

The draft keeps the *sequence* (which is the part you forget) and leaves the
judgement parts empty on purpose: 判据/失败分支 must come from a human reading
the trace, otherwise the chain teaches the model the wrong lesson.  Drafts land
in ``chains/_drafts/`` and are ignored by the prompt/selector until you move
them out of that folder and fill in the blanks.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LOGS = ROOT / "logs"
DRAFT_DIR = ROOT / "chains" / "_drafts"

BUCKETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("侦察", ("ls ", "ls -", "file ", "strings", "checksec", "readelf", "xxd", "find ", "unzip", "7z ", "cat ")),
    ("静态分析", ("objdump", "r2 ", "radare2", "ghidra", "gdb", "dis ", "analyze", "rabin2", "nm ", "nm-", "capstone", "ida")),
    ("编写利用/脚本", ("python", "pwntools", "gcc ", "g++ ", "make", "nasm", "unicorn", "sage", "z3")),
    ("验证与提交", ("submit_flag", "run ", "nc ", "curl", "wget", "sha256", "md5")),
)

# Pentest stages: the order matters because the first matching bucket wins.  The
# proof bucket comes first so that "cat /challenge/flag.txt" lands on the impact
# step instead of the generic recon bucket that owns plain ``curl``.
PENTEST_BUCKETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("影响证明/取证", ("flag.txt", "submit_flag", "whoami", "uname -a", "hostname", "proof")),
    ("利用与绕过", ("--tamper", "bypass", "base64 -d", "nc -e", "bash -i", "reverse", "chmod +x", "/bin/sh", "unsafe", "exec(")),
    ("漏洞验证/PoC", ("sqlmap", "poc.py", "payload", "inject", "ssrf", "traversal", "rce", "xss", "-d '", "curl -x post", "curl -s -x post")),
    ("攻击面枚举", ("ffuf", "gobuster", "dirb", "feroxbuster", "nikto", "nuclei", "wfuzz", "arjun", "katana", "gospider", "robots.txt", "swagger")),
    ("侦察/指纹", ("nmap", "whatweb", "wafw00f", "curl", "wget", "nc ", "ping ", "dig ", "openssl s_client", "/dev/tcp")),
)

# Opening moves that do not hit a bucket keyword but are still reconnaissance:
# reading the brief, looking at the workspace, checking what the box is.
_RECON_OPENERS: tuple[str, ...] = (
    "ls",
    "pwd",
    "cat ",
    "find ",
    "file ",
    "stat ",
    "head ",
    "tail ",
    "grep ",
    "sed ",
    "env",
    "id",
    "uname",
    "python3 -c",
    "update_plan",
    "recall",
)


@dataclass
class Stage:
    title: str
    tools: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)


def _bucket(text: str, buckets: tuple[tuple[str, tuple[str, ...]], ...] = BUCKETS) -> str:
    low = text.lower()
    for title, needles in buckets:
        if any(needle in low for needle in needles):
            return title
    return "其他"


def _command_of(args: object) -> str:
    if isinstance(args, dict):
        for key in ("command", "path", "url", "name"):
            if args.get(key):
                return str(args[key])
        return json.dumps(args, ensure_ascii=False)[:160]
    try:
        parsed = json.loads(str(args or "{}"))
    except json.JSONDecodeError:
        return str(args or "")[:160]
    if isinstance(parsed, dict):
        for key in ("command", "path", "url", "name"):
            if parsed.get(key):
                return str(parsed[key])
    return str(args or "")[:160]


# Bookkeeping the harness puts in the workspace is not part of a solution.  Be
# narrow on purpose: "/challenge/flag.txt" inside a payload is the actual
# exploit, so only drop the obvious scaffolding probes.
_HARNESS_NOISE = re.compile(
    r"metadata\.yml|/tools\.txt|/challenge/distfiles"
    r"|^\s*ls\s+-la\s+/challenge/?\s*$"
    r"|^\s*ls\s+-la\s+/challenge/(?:\s|2>|workspace)"
    r"|^\s*\{\}\s*$",
    re.IGNORECASE,
)
_META_TOOLS = frozenset(
    {"update_plan", "recall", "remember", "check_findings", "notify_coordinator"}
)

# A command that printed one of these did not reach the target.  Recording it as
# a dead end is the difference between "the playbook starts from a working
# request" and "next time we spend five steps rediscovering that 127.0.0.1 is
# the sandbox, not the lab".
_FAIL_SIGNALS = (
    "Connection refused",
    "No route to host",
    "Could not resolve host",
    "Connection timed out",
    "command not found",
)

# Fingerprint headers a pentest chain can be recognised by next time.  Kept to
# the ones that name a product/version or expose a routing quirk.  ``curl -v``
# prefixes response headers with "< ", so the marker is optional.
_SIGNAL_RE = re.compile(
    r"^[<*>]?\s*(server|x-powered-by|x-aspnet-version|x-generator|x-confluence-[a-z-]+|www-authenticate):\s*(.{1,90})$",
    re.IGNORECASE,
)
# Many apps (Tomcat, Spring, phpMyAdmin) omit the Server header on the default
# page but put the product/version in <title>; that is what the model actually
# read to pick the CVE.
_TITLE_RE = re.compile(r"<title[^>]*>(.{1,120}?)</title>", re.IGNORECASE | re.DOTALL)
# Error pages ("HTTP Status 500 – Internal Server Error") are symptoms of a
# probe, not fingerprints of a product; they must never be advertised as a
# reason to recall this chain.
_GENERIC_TITLE_RE = re.compile(
    r"^(?:HTTP Status|Error|Oops|Whitelabel|Index of|403\b|404\b|500\b)",
    re.IGNORECASE,
)
# A final command such as ``curl '.../s.jsp?cmd=cat /flag.txt'`` is useless
# without the upload that put s.jsp there.  When the last command references a
# file name, keep the earlier command that planted it as the setup step.
_ARTIFACT_RE = re.compile(
    r"[\w./-]+\.(?:jsp|jspx|php\d?|phtml|asp|aspx|war|jar|py|sh|pl|txt|xml|json|ya?ml)",
    re.IGNORECASE,
)
_SETUP_HINTS = ("put ", "> ", ">>", "printf", "echo ", "cp ", "mv ", "wget", "-o ", "upload", "cat >", "base64 -d")
# Services without Server/title headers still announce themselves in the body
# (Elasticsearch: {"tagline": "You Know, for Search", "number": "1.1.1"}).
_BODY_SIGNAL_RE = re.compile(r'"(tagline|number|version)"\s*:\s*"([^"]{1,60})"', re.IGNORECASE)


def _setup_command(payload: str, history: list[str]) -> str:
    names = {
        match.group(0).rsplit("/", 1)[-1].lower()
        for match in _ARTIFACT_RE.finditer(payload)
        if match.group(0).rsplit("/", 1)[-1].lower() != "flag.txt"
    }
    if not names:
        return ""
    for command in reversed(history):
        low = command.lower()
        if any(name in low for name in names) and any(hint in low for hint in _SETUP_HINTS):
            return command
    return ""


@dataclass
class TraceFacts:
    """Everything the playbook needs that is not in the command sequence."""

    evidence: str = ""
    payload: str = ""
    payload_truncated: bool = False
    setup: str = ""
    failures: list[str] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)
    signal_command: str = ""
    result_heads: dict[str, str] = field(default_factory=dict)


def _args_dict(args: object) -> dict:
    if isinstance(args, dict):
        return args
    try:
        parsed = json.loads(str(args or "{}"))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def collect_facts(path: Path) -> TraceFacts:
    """Pull the final payload, the submit evidence and observable dead ends.

    ``parse_trace`` is deliberately unchanged (callers unpack two values), so
    the extra facts are read in a second pass over the same small file.
    """
    facts = TraceFacts()
    pending = ""
    pending_len = 0
    history: list[str] = []
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind == "tool_call":
            tool = str(event.get("tool") or "")
            args = _args_dict(event.get("args"))
            if tool == "bash":
                command = str(args.get("command") or "").strip()
                if command:
                    pending = command
                    pending_len = len(str(event.get("args") or ""))
                    history.append(command)
                    del history[:-6]
            elif tool == "submit_flag":
                evidence = str(args.get("evidence") or "").strip()
                if evidence:
                    facts.evidence = evidence
                if pending:
                    facts.payload = pending
                    facts.payload_truncated = pending_len >= 1990
                    facts.setup = _setup_command(pending, [cmd for cmd in history if cmd != pending])
        elif kind == "tool_result" and str(event.get("tool") or "") == "bash":
            text = str(event.get("result") or "")
            if pending and text.strip() and pending not in facts.result_heads:
                head_lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:3]
                head = " | ".join(head_lines)[:160]
                if head:
                    facts.result_heads[pending] = head
            title = _TITLE_RE.search(text)
            if title:
                label = re.sub(r"\s+", " ", title.group(1)).strip()
                signal = "默认页标题 " + label
                if label and not _GENERIC_TITLE_RE.match(label) and signal not in facts.signals and len(facts.signals) < 3:
                    facts.signals.append(signal)
                    if pending and not facts.signal_command:
                        facts.signal_command = pending.splitlines()[0].strip()
            for raw in text.splitlines():
                if len(facts.signals) >= 3:
                    break
                match = _SIGNAL_RE.match(raw.strip())
                if not match:
                    continue
                signal = f"{match.group(1)}: {match.group(2).strip()}"
                if signal not in facts.signals:
                    facts.signals.append(signal)
                    if pending and not facts.signal_command:
                        facts.signal_command = pending.splitlines()[0].strip()
            for match in _BODY_SIGNAL_RE.finditer(text):
                if len(facts.signals) >= 3:
                    break
                signal = f"响应字段 {match.group(1)}: {match.group(2).strip()}"
                if signal not in facts.signals:
                    facts.signals.append(signal)
                    if pending and not facts.signal_command:
                        facts.signal_command = pending.splitlines()[0].strip()
            marker = next((m for m in _FAIL_SIGNALS if m.lower() in text.lower()), "")
            if not marker or not pending or pending in seen:
                continue
            seen.add(pending)
            first = pending.splitlines()[0].strip()[:110]
            facts.failures.append(f"{first} → {marker}")
            if len(facts.failures) >= 3:
                facts.failures = facts.failures[-3:]
    if not facts.payload and pending:
        facts.payload = pending
        facts.payload_truncated = pending_len >= 1990
    return facts


def parse_trace(path: Path) -> tuple[dict, list[tuple[str, str]]]:
    meta: dict = {}
    calls: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind == "start":
            meta = event
        elif kind == "tool_call":
            tool = str(event.get("tool") or "")
            command = _command_of(event.get("args"))
            if tool in _META_TOOLS or _HARNESS_NOISE.search(command):
                continue
            calls.append((tool, command))
    return meta, calls


def build_stages(
    calls: list[tuple[str, str]],
    buckets: tuple[tuple[str, tuple[str, ...]], ...] = BUCKETS,
) -> list[Stage]:
    stages: list[Stage] = []
    recon_title = "侦察/指纹" if buckets is PENTEST_BUCKETS else "侦察"
    seen_titles: dict[str, int] = {}
    last_title = ""
    for tool, command in calls:
        title = _bucket(f"{tool} {command}", buckets)
        # An unmatched command is almost always a continuation of what came
        # before (a payload heredoc, a follow-up grep); folding it into the
        # previous stage keeps the chain readable instead of alternating with
        # twelve "其他" blocks.
        if title == "其他" and stages:
            title = last_title
        elif title == "其他":
            low = command.lower()
            title = recon_title if any(low.startswith(w) or w in low for w in _RECON_OPENERS) else "其他"
        if not stages or last_title != title:
            # A failed exploit attempt is often followed by re-recon; keeping
            # both stages but labelling the second one makes the retry visible
            # instead of looking like a duplicated heading.
            seen_titles[title] = seen_titles.get(title, 0) + 1
            label = title if seen_titles[title] == 1 else f"{title}（复测 {seen_titles[title] - 1}）"
            stages.append(Stage(title=label))
            last_title = title
        stage = stages[-1]
        if tool not in stage.tools:
            stage.tools.append(tool)
        line = command.splitlines()[0].strip()
        if line and line not in stage.commands:
            stage.commands.append(line if len(line) <= 140 else line[:137] + "…")
    return _merge_short(stages)


def _merge_short(stages: list[Stage], keep: int = 8) -> list[Stage]:
    """Keep the skeleton short: fold the thinnest stage into its neighbour."""
    while len(stages) > keep:
        thinnest = min(range(len(stages)), key=lambda i: len(stages[i].commands))
        target = 1 if thinnest == 0 else thinnest - 1
        donor = stages[thinnest]
        sink = stages[target]
        sink.commands.extend(cmd for cmd in donor.commands if cmd not in sink.commands)
        sink.tools.extend(tool for tool in donor.tools if tool not in sink.tools)
        del stages[thinnest]
    return stages


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", text.lower()).strip("-")
    return slug or "chain"


def _plan_fields(plan_text: str) -> tuple[str, list[str], list[str], list[str]]:
    """Split ``Plan.render()`` back into its four sections.

    Returns ``(hypothesis, ruled_out, evidence, todos)``; anything the model
    never wrote stays empty so the draft can say "no record" instead of
    inventing a lesson.
    """
    hypothesis = ""
    ruled_out: list[str] = []
    evidence: list[str] = []
    todos: list[str] = []
    in_todo = False
    for line in (plan_text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("HYPOTHESIS:"):
            hypothesis = stripped.split(":", 1)[1].strip()
            in_todo = False
        elif stripped.startswith("RULED OUT"):
            body = stripped.split(":", 1)[1] if ":" in stripped else ""
            ruled_out = [part.strip() for part in body.split("|") if part.strip()]
            in_todo = False
        elif stripped.startswith("EVIDENCE:"):
            body = stripped.split(":", 1)[1]
            evidence = [part.strip() for part in body.split("|") if part.strip()]
            in_todo = False
        elif stripped == "TODO:" or stripped.endswith("TODO:"):
            in_todo = True
        elif in_todo and stripped.startswith("["):
            # Plan.render() indents checklist lines ("  [ ] step"); a TODO body
            # may legitimately contain brackets, so match on the leading mark.
            todos.append(stripped)
    return hypothesis, ruled_out, evidence, todos


def _lookup_result(results: dict[str, str], command: str) -> str:
    """Stage commands are shortened for display; map them back to real output."""
    if command in results:
        return results[command]
    plain = command.replace("…", "").strip()
    for key, value in results.items():
        if key.startswith(plain[:100]) or plain.startswith(key.splitlines()[0].strip()[:100]):
            return value
    return ""


def render(
    meta: dict,
    trace_name: str,
    stages: list[Stage],
    *,
    plan_text: str = "",
    profile: str = "ctf",
    evidence: str = "",
    payload: str = "",
    payload_truncated: bool = False,
    setup: str = "",
    failures: list[str] | None = None,
    signals: list[str] | None = None,
    signal_command: str = "",
    results: dict[str, str] | None = None,
) -> str:
    challenge = str(meta.get("challenge") or trace_name)
    category = str(meta.get("category") or "").lower()
    if not category:
        category = str(meta.get("direction") or "").lower()
    direction = "re"
    for key in ("pwn", "web", "misc", "crypto"):
        if key in category:
            direction = key
            break
    stage_names = [f"{index + 1}. {stage.title}" for index, stage in enumerate(stages)]
    lines = [
        "---",
        f"name: draft/{slugify(challenge)}",
        f"description: TODO 一句话说明「{challenge}」这类题的解法骨架",
        "when_to_use: TODO 进入信号（看到什么就该想起这条链）",
        f"categories: [{direction}]",
        "keywords: [TODO, TODO]",
        f"stages: [{', '.join(stage_names)}]",
        f"profile: {profile}",
        f"source: {trace_name}",
        "---",
        "",
        f"> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 {len(stages)} 个阶段、{sum(len(s.commands) for s in stages)} 个动作。",
        "> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。",
        "",
    ]

    # 1) 触发信号: the first thing that told the solver what this target is.
    lines += ["## 触发信号（看到这些就该想起这条链）", ""]
    recon = next((stage for stage in stages if stage.title in ("侦察/指纹", "侦察")), None)
    signals = signals or []
    if signals:
        lines += [f"- 实测指纹：`{signal}`" for signal in signals]
    if recon:
        if signals and signal_command:
            # The command that actually produced the fingerprint is the one to
            # remember; extra probes at this point are usually dead ends
            # (127.0.0.1 vs host.docker.internal) and only add noise.
            lines.append(f"- 侦察动作：`{signal_command}`")
        else:
            failed = [item.split(" → ")[0] for item in (failures or [])]
            ticks = [
                command
                for command in recon.commands
                if command != signal_command and not any(command.startswith(head[:60]) for head in failed if head)
            ]
            if signal_command:
                ticks.insert(0, signal_command)
            for command in ticks[:2]:
                lines.append(f"- 侦察动作：`{command}`")
    if signals or recon:
        lines += ["", "认出产品/版本（看 `Server`/`X-Powered-By` 头、默认页标题、报错页、banner）后，再按下面的阶段打。", ""]
    else:
        lines += ["- TODO trace 里没有侦察动作，手动补：banner / Server 头 / 默认页 / 报错分别是什么。", ""]

    # 2) 关键 payload: the last command before submit_flag, never truncated.
    lines += ["## 关键 payload（最后一次利用，原样照抄）", ""]
    if setup:
        lines += ["先落地（前一步，原样照抄）：", "", "```bash", setup, "```", "", "再触发：", ""]
    if payload:
        lines += ["```bash", payload, "```", ""]
        if payload_truncated:
            lines += ["> 注意：trace 只保留前 2000 字符，超长脚本需回 workspace 补全。", ""]
    else:
        lines += ["- TODO 未从 trace 提取到最终利用命令（submit_flag 前没有 bash 调用）。", ""]

    # 3) 判据: the model's own evidence string on submit_flag.
    lines += ["## 判据（怎么知道打成了）", ""]
    if evidence:
        lines += [f"> {evidence}", "", "依据：`submit_flag` 的 `arguments.evidence`（模型自己写下的证据）。", ""]
    else:
        lines += ["- TODO 本次 trace 没有 submit_flag evidence，手动补：看到什么输出才算成功。", ""]

    # 4) 实测记录: hypothesis + dead ends, straight from the model's plan.
    hypothesis, ruled_out, plan_evidence, todos = _plan_fields(plan_text)
    lines += ["## 实测记录（agent 自己的假设与死路）", ""]
    if hypothesis:
        lines.append(f"- **HYPOTHESIS**：{hypothesis}")
    else:
        lines.append("- **HYPOTHESIS**：（本次 trace 没有 `update_plan` 记录）")
    if ruled_out:
        lines.append("- **RULED OUT**：")
        lines += [f"  - {item}" for item in ruled_out]
    elif failures:
        lines.append("- **RULED OUT**（模型未写入 plan；以下失败来自 trace，下次别重踩）：")
        lines += [f"  - `{item}`" for item in failures]
    else:
        lines.append("- **RULED OUT**：（本题没有记录死路）")
    if plan_evidence:
        lines.append("- **EVIDENCE**：" + "；".join(plan_evidence))
    if todos:
        lines.append("- **TODO**：" + " ".join(todos))
    lines.append("")

    fail_by_head = {}
    for failure in failures or []:
        head, _, marker = failure.partition(" → ")
        if head:
            fail_by_head[head.strip()[:60]] = marker.strip()

    for index, stage in enumerate(stages, start=1):
        lines += [f"## {index}. {stage.title}", ""]
        lines.append("动作：")
        for command in stage.commands[:6]:
            lines.append(f"- `{command}`")
        lines.append("")
        last = ""
        for command in reversed(stage.commands):
            observed = _lookup_result(results or {}, command)
            if not observed or observed.startswith("total ") or re.match(r"code (?:000|[45]\d\d)\b", observed):
                continue
            head_key = command.splitlines()[0].strip()[:60]
            if head_key in fail_by_head and not observed.startswith(("{", "HTTP/1.1 2", "HTTP/1.0 2", "code 2")):
                continue
            last = command
            break
        if last:
            lines.append(f"判据：上次实测最后一步返回 `{_lookup_result(results or {}, last)}`；下次看到同类回显再往下打。")
        else:
            lines.append("判据：TODO 怎么确认这一步真的成功了（能说出具体证据）")
        lines.append("")
        failed = next(
            ((command, fail_by_head[command.splitlines()[0].strip()[:60]])
             for command in stage.commands
             if command.splitlines()[0].strip()[:60] in fail_by_head),
            None,
        )
        if failed:
            lines.append(f"失败分支：`{failed[0]}` 曾实测失败（{failed[1]}），先修好这条路再重试。")
        else:
            lines.append("失败分支：TODO 不满足判据时回到哪一步、换成什么")
        lines.append("")
    return "\n".join(lines)


def harvest(path: Path | str, *, profile: str = "ctf", plan_text: str = "") -> Path | None:
    """Turn one trace into a draft chain.  Returns the path it wrote, or None."""
    path = Path(path)
    if not path.exists():
        return None
    meta, calls = parse_trace(path)
    if not calls:
        return None
    # submit_flag is the verification step, not a technique: its JSON args used
    # to pollute the last stage and hid the real exploit command.
    staged_calls = [(tool, command) for tool, command in calls if tool != "submit_flag"]
    buckets = PENTEST_BUCKETS if profile == "pentest" else BUCKETS
    stages = build_stages(staged_calls or calls, buckets)
    facts = collect_facts(path)
    stem = path.stem
    # trace-<CHALLENGE>-<model>-<stamp>.jsonl -> CHALLENGE
    parts = stem.split("-")
    guess = parts[1] if len(parts) > 2 and parts[0] == "trace" else stem
    title = str(meta.get("challenge") or guess)
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    target = DRAFT_DIR / f"{slugify(title)}.md"
    target.write_text(
        render(
            meta,
            path.name,
            stages,
            plan_text=plan_text,
            profile=profile,
            evidence=facts.evidence,
            payload=facts.payload,
            payload_truncated=facts.payload_truncated,
            setup=facts.setup,
            failures=facts.failures,
            signals=facts.signals,
            signal_command=facts.signal_command,
            results=facts.result_heads,
        ),
        encoding="utf-8",
    )
    return target


def latest_traces(count: int) -> list[Path]:
    return sorted(LOGS.glob("trace-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:count]


def main() -> int:
    args = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    count = 1
    if "--latest" in sys.argv:
        index = sys.argv.index("--latest")
        count = int(sys.argv[index + 1]) if len(sys.argv) > index + 1 else 1
        args = [p for p in args if p != str(count)]
        paths = latest_traces(count)
    else:
        paths = [Path(arg) for arg in args]
    if not paths:
        print("usage: harvest_chain.py <trace.jsonl> | --latest N [--profile pentest]")
        return 2

    profile = "ctf"
    if "--profile" in sys.argv:
        index = sys.argv.index("--profile")
        if len(sys.argv) > index + 1:
            profile = sys.argv[index + 1].strip().lower() or "ctf"

    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for path in paths:
        if not path.exists():
            print(f"missing: {path}")
            continue
        target = harvest(path, profile=profile)
        if target is None:
            print(f"no tool calls in {path.name} - skipped")
            continue
        written.append(target)
        print(f"draft: {target}  ({profile})")
    if written:
        print("")
        print("下一步：补完 判据/失败分支 → 移到 chains/<方向>/ → 跑 scripts/chain_report.py 看库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
