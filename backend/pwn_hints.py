"""When a binary actually crashes, tell the model what to check next.

The observed failure mode on stack challenges is not "no idea", it is *not
looking*: the payload crashes, and the model changes three things at once or
abandons the approach instead of asking "did my input reach the return address?".
A crash is the single most informative event in a pwn run, so it earns a
deterministic checklist keyed to what kind of crash it was.
"""

from __future__ import annotations

import re

# Ordered: the first match wins, so the specific ones come first.
_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("canary", re.compile(r"stack smashing detected|__stack_chk_fail|\*\*\* stack smashing", re.I)),
    ("heap", re.compile(r"free\(\): invalid|malloc\(\): |double free|corrupted size vs\. prev_size|tcache", re.I)),
    ("abort", re.compile(r"\bSIGABRT\b|\bexit(?:ed)?(?: with)?(?: code:?)? ?(?:134|6)\b", re.I)),
    (
        "segv",
        re.compile(
            r"\bSIGSEGV\b|segmentation fault|core dumped|\bexit(?:ed)?(?: with)?(?: code:?)? ?(?:139|-11)\b",
            re.I,
        ),
    ),
)

_BASE = (
    "[崩溃观测 · reach-proof] 刚才是 {kind} —— 先证明「我的输入真的走到了崩溃点」，再谈利用。"
    "按顺序做，一次只改一个变量：\n"
    "1) 谁崩的：`gdb --batch -q -ex 'run < payload' -ex 'info registers eip esp ebp' "
    "-ex 'x/8i $eip' -ex 'bt' ./bin`（pwntools 用 `gdb.debug`）。EIP=0x41414141 → 直接量偏移；"
    "EIP 落在 libc/plt → 你只是「跳到了某处」，还没控制。\n"
    "2) 偏移用模式串算，不要猜：`python3 -c \"from pwn import *; print(cyclic(200).decode())\"`，"
    "崩溃后 `cyclic_find(eip)`；确认偏移的判据是「崩溃地址正好是模式串里第 N 个字节」。\n"
    "3) 三个开关一次查完：`checksec --file=./bin`（或 `readelf -h -l`）：canary / NX / PIE。"
    "canary 会先炸在 stack smashing；NX 决定要不要 ROP；PIE 决定基址从哪来。\n"
    "4) 把「这条命令 + 这次崩溃地址」写进 plan 的 EVIDENCE，不要把多个假设一起改。"
)

_ARCH_I386 = (
    "\n5) **32 位 cdecl**：ret2libc/ret2plt 里函数返回后**必须自己清栈**"
    "（`add esp, 0x34` 或等长的 `pop;pop;ret` 填充），否则下一个函数拿到错位参数会再崩一次"
    "——这是 i386 题「exploit 差一点」最常见的原因。参数走栈，按 `[ret][arg1][arg2][返回地址]` 排布。"
)

_PIE = "\n6) PIE 开着且你没泄露基址时，绝对地址全是猜的；先找一个输出点（puts/printf/写文件）把地址漏出来。"

_ARCH_RE = re.compile(r"ELF 32|80386|i386|32-bit", re.I)


def crash_kind(text: str) -> str:
    """Classify an observation as canary / heap / abort / segv, else ''."""
    if not text:
        return ""
    for kind, pattern in _KINDS:
        if pattern.search(text):
            return kind
    return ""


def hint(kind: str, *, arch: str = "", pic: bool = False) -> str:
    """Checklist for this crash, with the arch-specific tail when relevant."""
    if not kind:
        return ""
    text = _BASE.format(kind=kind)
    if "i386" in arch.lower() or arch.strip() == "32":
        text += _ARCH_I386
    if pic:
        text += _PIE
    return text


def notice(text: str, *, arch: str = "", pic: bool = False) -> str:
    """Convenience: classify then render, returning '' when nothing crashed.

    The arch tail is added automatically when the observation itself says we are
    looking at a 32-bit binary (``ELF 32-bit``/``Intel 80386``) — the model has
    already run ``file``/``readelf`` by the time anything crashes.
    """
    if not arch and text and _ARCH_RE.search(text):
        arch = "i386"
    return hint(crash_kind(text), arch=arch, pic=pic)
