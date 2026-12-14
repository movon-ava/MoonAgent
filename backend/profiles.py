"""Operating profiles: CTF flag capture vs. authorized penetration testing.

Both profiles share one non-negotiable rule: the chain of thought has to be
accumulated (plan / ruled-out list / evidence / reusable playbooks), because
that accumulation is what makes the next task cheaper than this one.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["PROFILES", "Profile", "get_profile", "profile_names", "render_profile"]


@dataclass(frozen=True)
class Profile:
    """A named way of working, rendered into the solver's system prompt."""

    key: str
    label: str
    objective: str
    scope: tuple[str, ...]
    phases: tuple[str, ...]
    deliverable: str


CTF = Profile(
    key="ctf",
    label="CTF 解题",
    objective="拿到本题 flag 并提交通过；只有判题返回 CORRECT 才算解出。",
    scope=(
        "只操作题目给的环境：连接串 host:port、附件、本地容器。",
        "不对比赛平台本身、其他队伍或其他题目做任何操作。",
        "破坏性命令（rm -rf、drop table、格式化）不做，除非它正是题目要求的利用步骤。",
        "flag 必须来自真实输出；没见过的值不提交。",
    ),
    phases=(
        "侦察：指纹（框架/服务/版本）、目录与路由、参数、报错原文。",
        "定位入口：哪个输入被服务端信任（参数、请求头、文件名、反序列化点）。",
        "最小 PoC：用最小输入证明假设（回显/延时/差异响应），先证伪再深入。",
        "推到能读 flag：只走必要步骤，拿到就停。",
        "收尾：确认 flag 形状、提交、写清命中路径。",
    ),
    deliverable="解出后沉淀 writeup：入口 → 根因 → 关键 payload/命令 → 为什么有效。",
)

PENTEST = Profile(
    key="pentest",
    label="授权攻防渗透",
    objective=(
        "在授权范围内完成一次评估：证明风险并拿到受保护的目标物（flag / 管理员数据），"
        "留下可复核的证据链。"
    ),
    scope=(
        "严格限定在给定 target（IP/域名/端口）内；范围外的主机一律不碰，哪怕网络可达。",
        "不做破坏性、持久化、横向扩散动作：不删改业务数据、不装后门、不建账号、不清日志。",
        "控制速率：不做拒绝服务式扫描，大批量请求前先用小样本确认行为。",
        "敏感数据拿到即止并打码，不批量导出、不针对真实用户。",
        "每条结论都要有证据：命令、原始响应、时间戳；没有证据的推断标成「待验证」。",
    ),
    phases=(
        "侦察：指纹与边界防护识别（Server 头、WAF/代理报错页、跳转行为），"
        "再枚举目录、路由、参数、角色与功能点。",
        "攻击面梳理：把「每个可控输入 × 每个信任边界」列出来，按可达性和收益排序。",
        "漏洞验证：先构造最小 PoC 证明假设成立（回显/延时/差异响应/越权数据），"
        "一次只改一个变量。",
        "绕过与利用：被 WAF/过滤挡住时优先试编码、分块、参数污染、大小写与注释、"
        "协议层差异，而不是加大 payload。",
        "影响证明：把 PoC 推到能拿到受保护 flag / 管理员可见数据的程度，只走必要步骤。",
        "取证与复盘：记录入口、payload、响应、时间戳，形成可复现的路径。",
    ),
    deliverable="结束后写报告：范围 → 攻击面 → 漏洞与 PoC → 影响 → 修复建议 → 证据附录。",
)

AUDIT = Profile(
    key="audit",
    label="代码审计",
    objective=(
        "在给定代码库里找出真实可利用的漏洞链：从用户可控输入（source）到危险操作（sink）"
        "可达，且有能在本地复现的 PoC。不可复现的「疑似」只能算待验证假设。"
    ),
    scope=(
        "只读目标代码库；不修改源码、不提交、不推送。",
        "不在生产环境验证：PoC 只在本地/授权实例上跑（vulhub compose 或测试用例）。",
        "真实凭据、内部地址、用户数据在报告里打码。",
        "每条结论都要能指到 file:line 与数据流：入口参数 → 中间处理 → sink。",
    ),
    phases=(
        "建图：先看仓库结构、语言/框架、入口（路由、控制器、CLI、消息消费者）、依赖清单。",
        "列 source：HTTP 参数/头/Cookie、文件上传、反序列化入口、配置与模板输入、"
        "以及被当作可信的第三方返回。",
        "列 sink：命令执行、SQL/NoSQL 拼接、模板渲染、文件读写、反序列化、SSRF、"
        "路径拼接、依赖版本已知漏洞。",
        "追数据流：从 source 沿调用链追到 sink，逐个检查中间是否有校验/白名单/转义；"
        "被 sanitizer 挡住的分支写进「已排除」，不要绕回。",
        "验证：最小 PoC 跑通（本地起服务、构造请求或单测），一次只改一个变量；"
        "静态可疑但无法复现的，标成待验证而不是结论。",
        "成文：入口 → 数据流 → sink → 影响 → PoC → 修复建议。",
    ),
    deliverable=(
        "审计报告：每条发现给出 file:line、完整数据流、复现步骤与影响；"
        "无发现的模块也要写「查了什么、为什么安全」。"
    ),
)

PROFILES: dict[str, Profile] = {CTF.key: CTF, PENTEST.key: PENTEST, AUDIT.key: AUDIT}

_ALIASES = {
    "": "ctf",
    "ctf": "ctf",
    "jeopardy": "ctf",
    "解题": "ctf",
    "pentest": "pentest",
    "penetration": "pentest",
    "red": "pentest",
    "redteam": "pentest",
    "awd": "pentest",
    "渗透": "pentest",
    "攻防": "pentest",
    "audit": "audit",
    "codeaudit": "audit",
    "code-audit": "audit",
    "sa": "audit",
    "审计": "audit",
    "代码审计": "audit",
}


def get_profile(name: str | None) -> Profile:
    """Resolve a profile name (tolerant of aliases and casing)."""
    key = (name or "").strip().lower()
    return PROFILES[_ALIASES.get(key, "ctf")]


def profile_names() -> list[str]:
    return list(PROFILES)


def _accumulation(has_plan_tool: bool) -> list[str]:
    """The part that must never be dropped, whatever the profile."""
    if has_plan_tool:
        write_line = (
            "- 计划用 `update_plan` 维护四行：假设（同一时刻只一个）、已排除（永不重试）、"
            "证据（字面事实）、TODO（≤4 条）；每 5 步会回显，动手前先读 RULED OUT。"
        )
    else:
        write_line = (
            "- 本环境没有 `update_plan` 工具：把同样的四行写进 `workspace/NOTES.md`，"
            "每 5 步用 `cat` 回读一次，别靠记忆。"
        )
    return [
        "## 思维链积累 / ACCUMULATION（两种准则都必须做，任何一题都不能省）",
        write_line,
        "- 死路必须落盘：换方向前先把「试过什么、为什么无效」写进已排除，避免绕回同一条死路。",
        "- 事实优于推理：亲眼看到的路径、字节、响应头、报错原文才写进证据；推测标「待验证」。",
        "- 复用既有资产：先看 skills / chains / 队友笔记，别从零重造。",
        "- 本轮新学到的套路必须沉淀成一条可复用经验（skills、chains 或 memory），下一题直接可用。",
        "- 收尾时输出「入口 → 根因 → 关键动作 → 影响」，这段就是留给下一轮的积累。",
        "",
    ]


def render_profile(name: str | None, *, has_plan_tool: bool = False) -> list[str]:
    """Markdown lines for the profile section (empty name falls back to CTF)."""
    p = get_profile(name)
    lines = [
        f"## 工作准则 / OPERATING PROFILE：{p.label}",
        f"**目标**：{p.objective}",
        "",
        "**授权边界（越界即失败）**：",
        *[f"- {item}" for item in p.scope],
        "",
        "**打法**：",
        *[f"{i}. {phase}" for i, phase in enumerate(p.phases, 1)],
        "",
        f"**交付**：{p.deliverable}",
        "",
        *_accumulation(has_plan_tool),
    ]
    return lines
