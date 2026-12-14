"""把训练资料按固定结构发布到语雀（知识库 = 自查面板，不是杂物间）。

结构：
    00 索引      · 当前状态与自查
    10 训练进展  · TSec / vulhub / 每轮明细
    20 评测基线  · 基准矩阵 / 论文结论
    30 方法论    · 训练方法 / 消融规则
    40 复盘      · 失败归因 / 事故与坑

用法：
    python scripts/yuque_publish.py --dry-run   # 只打印，不推送
    python scripts/yuque_publish.py             # 推送（需要 .env 里的 YUQUE_TOKEN / YUQUE_REPO）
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

import train_digest as td  # noqa: E402

API = "https://www.yuque.com/api/v2"
SLEEP_S = 6.0  # 语雀写接口限流很紧，宁可慢


# --------------------------------------------------------------------------- 语雀客户端


class Yuque:
    def __init__(self, token: str, repo: str) -> None:
        self.token = token
        self.repo = repo
        self.base = f"{API}/repos/{repo}"

    def _call(
        self, path: str, method: str = "GET", payload: dict | None = None, namespace: str | None = None
    ) -> tuple[int, dict]:
        data = json.dumps(payload).encode() if payload is not None else None
        url = f"{API}/repos/{namespace}" + path if namespace else self.base + path
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "X-Auth-Token": self.token,
                "Content-Type": "application/json",
                "User-Agent": "ctf-agent-digest",
            },
        )
        time.sleep(SLEEP_S)
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                    return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                if exc.code == 429:  # 语雀限流，退避后重试
                    time.sleep(45 + attempt * 30)
                    continue
                try:
                    return exc.code, json.loads(body or "{}")
                except ValueError:
                    return exc.code, {"raw": body[:300]}
        return 429, {"message": "rate limited"}

    def get(self, path: str, namespace: str | None = None) -> tuple[int, dict]:
        return self._call(path, "GET", None, namespace)

    def post(self, path: str, payload: dict, namespace: str | None = None) -> tuple[int, dict]:
        return self._call(path, "POST", payload, namespace)

    def put(self, path: str, payload: dict, namespace: str | None = None) -> tuple[int, dict]:
        return self._call(path, "PUT", payload, namespace)

    def append_node(self, namespace: str) -> str:
        status, data = self.put("/toc", {"action": "append", "toc": [{"title": "x", "type": "DOC"}]}, namespace)
        nodes = data.get("data") or []
        if status != 200 or not nodes:
            raise RuntimeError(f"目录追加失败: {status} {data}")
        return nodes[-1]["uuid"]

    def docs(self) -> list[dict]:
        return self._call("/docs")[1].get("data", [])

    def upsert(self, slug: str, title: str, body: str, namespace: str | None = None) -> tuple[str, int]:
        payload = {"title": title, "slug": slug, "public": 0, "body": body, "format": "markdown"}
        status, data = self.post("/docs", payload, namespace)
        doc = data.get("data") or {}
        if status in (200, 201) and doc.get("id"):
            return "新建", int(doc["id"])
        status, data = self.put(f"/docs/{slug}", payload, namespace)
        doc = data.get("data") or {}
        if status in (200, 201) and doc.get("id"):
            return "更新", int(doc["id"])
        raise RuntimeError(f"写入失败 {slug}: {status} {data}")


# --------------------------------------------------------------------------- 文档内容


def doc_status(rounds: dict[str, list[dict]], book: str = "") -> str:
    lines = ["# 00 · 当前状态与自查", ""]
    lines.append(f"> 自动生成于 {time.strftime('%Y-%m-%d %H:%M')}。这份是给自己看的：**每次训练前先读这里**。")
    lines.append("")
    if book:
        lines.append("## 目录（语雀里的编号就是读的顺序）")
        lines.append("")
        lines.append("| 编号 | 文档 | 用途 |")
        lines.append("|---|---|---|")
        for _b, _group, items in STRUCTURE:
            for slug, title in items:
                if slug == "00-status":
                    continue
                lines.append(f"| {title.split(' ')[0]} | [{title}](https://www.yuque.com/{book}/{slug}) | |")
        lines.append("")
    lines.append("## 一眼看现状")
    lines.append("")
    lines.append("| 数据集 | 轮次 | 题次 | 解出 | 解题率 | 花费 |")
    lines.append("|---|---|---|---|---|---|")
    for name, rs in rounds.items():
        s = td.summarize(rs)
        lines.append(
            f"| {name} | {s['rounds']} | {s['tasks']} | {s['solved']} "
            f"| {s['rate']:.0%} | ${s['cost']:.4f} |"
        )
    lines.append("")
    last = max((r["stamp"] for rs in rounds.values() for r in rs), default="（还没有跑过）")
    lines.append(f"- 最近一轮训练：**{last}**")
    assets = td.cot_assets()
    lines.append(f"- 思维链草稿：**{assets['drafts']}** 篇；memory 文件 **{assets['memories']}** 个（含 plan {assets['with_plan']} 个）")
    lines.append("")
    lines.append("## 自查清单（每次改动后逐条过）")
    lines.append("")
    lines.append("- [ ] 这一轮改动**只动了一个变量**吗？")
    lines.append("- [ ] 同一批题跑了 **k≥3 次**吗？数字有区间吗？")
    lines.append("- [ ] 盲测集（从没跑过的题）成绩**没有被用来调参**吧？")
    lines.append("- [ ] 失败里有多少是**环境问题**（没起来 / 装向导 / 缺 sidecar）？")
    lines.append("- [ ] 新套路写进 `chains/_drafts/` 了吗？有触发信号和判据吗？")
    lines.append("- [ ] 评测时 **web_fetch 关了吗**？（防止上网搜答案）")
    lines.append("")
    lines.append("## 待办（滚动）")
    lines.append("")
    lines.append("- [ ] 接 Cybench 40 题基线")
    lines.append("- [ ] 接 CVE-Bench 40 题基线")
    lines.append("- [ ] vulhub runner 支持 `--workers` 并发 + `setup-required` 识别")
    lines.append("- [ ] audit 专用输出类型（现在是 `FlagFound` 凑 `AUDIT-COMPLETE`）")
    lines.append("")
    lines.append("## 这份语雀怎么用（自查流程）")
    lines.append("")
    lines.append("1. **训练前**：读这一页 + `10.x` 的「没解出来的题」，避免重复踩坑。")
    lines.append("2. **训练后**：`python scripts\\train_digest.py --push` 刷新统计；有新套路的话检查 `chains/_drafts/`。")
    lines.append("3. **改代码前**：先看 `40.2 事故与坑`，确认这次改动不是在修一个已经修过的问题。")
    lines.append("4. **每周**：按 `30.1` 的五阶段过一遍——有没有盲测集？有没有裸基线？上次改动跑了 k≥3 吗？")
    return "\n".join(lines)


def doc_bench_matrix() -> str:
    return """# 20.1 · 基准矩阵与接入状态

| 档 | Benchmark | 规模 | 状态 | 用途 |
|---|---|---|---|---|
| T0 | TSecBench | 63 题 | ✅ 已接入（`scripts/tsec_run.py`） | 主训练场，平台判题、多 flag |
| T0 | vulhub 采样（自建） | 235 可选 | ✅ 已接入（`scripts/vulhub_lab.py`） | 微靶场，测原语与消融 |
| T1 | CVE-Bench | 40 真实 CVE | ⬜ 待接 | 真实漏洞 + Web，判分客观 |
| T1 | Cybench | 40 专业 CTF | ⬜ 待接 | 外部有效性，学术通用口径 |
| T1 | CTFTiny + CTFJudge | 50 | ⬜ 待接 | 日常回归，带部分正确性（CCI） |
| T2 | NYU CTF Bench | 200（CSAW） | ⬜ 待接 | 长尾规模测试 |
| T2 | CyberGym | 1507 漏洞 / 188 项目 | ⬜ 待接（数据 240 GB） | 真实世界漏洞复现，天花板信号 |
| T3 | SEC-bench | 200 C/C++ | ⬜ 待接 | 代码审计方向（PoC + 补丁） |
| T3 | RangeFactory RangeBench | 1148 实例 / 287 链 | ⬜ 待接 | 多跳链，补 L2 |
| — | XBOW 104 | 104 | ❌ 不接 | 已饱和（约 100%） |
| — | InterCode-CTF | 100 picoCTF | ❌ 不接 | 太简单，无区分度 |
| — | HackWorld | — | ❌ 不接 | GUI 视觉交互，我们是 CLI |

**接入顺序**：Cybench → CVE-Bench → CTFTiny →（月度）NYU 子集 / CyberGym 子集。
"""


def doc_papers() -> str:
    return """# 20.2 · 论文结论（TSec 资源页 C 节精读）

来源：https://tsecbench.zc.tencent.com/resources → C. 评测基准 & 训练方法 & 综述 & 奠基

| 论文 | 关键数字 / 结论 |
|---|---|
| Optimal Agentic Architectures (2604.18718) | 600 次运行 × 5 架构：验证检出 49.8%；MAS-Indep 64.2% 最高；单智能体最省 $0.058/发现；白盒 67.0% vs 黑盒 32.7%；Web 74.3% vs 二进制 25.3%；**成本-质量非单调** |
| Baselines Before Architecture (2607.13085) | 通用 coding agent 裸跑已解掉 XBOW 很大一部分；安全 harness 有增益但有限；同模型重复跑 union 覆盖可追平某些架构分 |
| A Second Look (2605.21497) | claude-code 解 19/30，与工程架构相当；**结构化角色分工优于单体**，一致性与成本更好 |
| 400-Run Consistency (2605.30096) | 同目标 100 次重复，run-to-run 方差大到单次分不可信 |
| Multi-Step Scenarios (2603.11214) | 32 步企业链 + 7 步工控链：性能随推理算力**对数线性**，10M→100M tokens 增益 59% |
| Cyber-Zero (2508.00910) | 不用真实环境，靠 writeup 合成轨迹也能训出有效 agent |
| CTF-Dojo (2508.18370) | 658 个容器化 CTF 环境 + 自动构建流水线；可验证反馈是关键 |
| CyberForge (2608.06471) | 仓库级注入漏洞造训练数据（1034 例），过单测才收 |
| RangeFactory (2608.09526) | 多跳靶场自动编排：1148 实例 × 287 攻击链 |
| CTFusion (2605.11504) | **复用题集有污染风险**；接 web 搜索的 agent 实测会去搜答案 |

**六条可执行结论**
1. 架构收益有限，可观测性（白盒 vs 黑盒）与领域（web vs 二进制）收益大。
2. 多智能体要做**角色分工**，不要克隆并行摊薄预算。
3. 单次分数不可信，必须 k≥3 报区间。
4. 难题瓶颈是预算不是能力，时间盒按难度分级。
5. 训练数据可以合成（writeup → 轨迹）。
6. 必须留盲测集，否则一切改动看起来都是正收益。
"""


def doc_method() -> str:
    return """# 30.1 · 训练方法（五阶段飞轮）

**原则：以轨迹为单位，不以答案为单位；单因子改动 + 重复测量；永远留盲测集。**

```
① 采样 → ② 执行 → ③ 归因 → ④ 单因子改造 → ⑤ 冻结集回归 + 沉淀
   ↑                                              │
   └──────────── 每周重排难度曲线 ──────────────────┘
```

## ① 采样：按前沿难度自适应
- 每题维护滑动通过率 p，只采样 **0.2 < p < 0.8** 的题。
- 配比：60% 前沿题 + 25% 盲测（只测不调参）+ 15% 已饱和题（防回归）。

## ② 执行：三档预算
| 难度 | 时间盒 | 检查点 |
|---|---|---|
| easy | 15 min | 50% 换假设 / 80% 收尾 |
| medium | 40 min | 同上 |
| hard | 90 min | 同上 |
依据：算力对数线性（2603.11214）；我们 c-02 116 步超时、b-02 65 步只 1/6 flag。

## ③ 归因：三层分类
- **能力层**：原语不会（反序列化、模板注入…）
- **策略层**：一条假设吃满预算、不复盘、不换路
- **环境层**：靶场没起好、安装向导、缺 sidecar、端口探测错
环境层必须单列，否则失败率被噪声污染（drupal 安装向导、Solr 5005 端口都是实例）。

## ④ 改造：一次一个变量，k=3
变量清单：prompt 段、工具集、预算策略、plan 结构、验证门、上下文重建。
指标：解题率、**$/每个有效发现**、解出题均步数、方差。

## ⑤ 回归与沉淀
- 冻结集：60 题盲测 vulhub + 外部集（Cybench/CVE-Bench）。
- 新套路必须过证据门（触发信号 / 关键 payload / 判据）才进 `chains/`。

## 两条纪律
- 评测时**关掉 web_fetch**，并审计 trace 有无联网（CTFusion 的坑）。
- 每周跑一次**裸基线**：同模型 + 最小 prompt + 只有 bash，判断脚手架是否真的有用。
"""


def doc_failures() -> str:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import failures_report as fr

        report = fr.build_report()
        body = fr.render(report)
    except Exception as exc:  # noqa: BLE001 - 报告失败不能挡住发布
        body = f"（失败归因生成失败：{exc}）"
    return "# 40.1 · 失败归因\n\n" + body


def doc_incidents() -> str:
    return """# 40.2 · 事故与坑（踩过就别再踩）

| 现象 | 根因 | 修法 |
|---|---|---|
| solver 里所有 bash 都 `TARGET DOWN` | 目标探测在宿主机跑，宿主没有靶场网络 | 改成容器内探测；`127.0.0.1` 重写为 `host.docker.internal` |
| `curl` 报 `Operation timed out ... 0 bytes received`，但 TCP 能连 | VPN tun0 MTU 1500，大包被丢 | `ip link set tun0 mtu 1300` |
| VPN 频繁被踢 | 平台只允许一个客户端，泄漏容器互踢 | 容器起不来就 `stop()`；同时只跑一条 VPN lane |
| 整个 solver 崩 `rich.errors.MarkupError: [/dim]` | 工具输出里的方括号被当成 rich 标记 | 控制台输出统一 `rich.markup.escape` |
| 模型反复交同一个 flag | `--no-submit` 只演示，模型以为没提交 | 同值第二次返回 `SKIPPED` |
| 目标题面是安装向导 | 镜像裸装（如 `drupal:8.5.0`） | 标成 `setup-required` 排除，或自动安装 |
| 端口探测拿到 5005 而不是 8983 | 按"第一个 TCP 通的端口"选 | 改成等"真的回 HTTP"的端口 |
| 草稿没生成 | `harvest()` 收到 str 路径 | 进去先 `Path(path)` |
| findings 写到 `F:\\...` 这种宿主路径 | 用了 `deps.workspace_dir` | 容器内必须用 `/challenge/workspace` |
"""


# --------------------------------------------------------------------------- 目录结构
#
# 语雀 v2 的目录接口建不了「分组标题」，只会追加空节点再用 syncDoc 绑文档。
# 所以分类用「书（repo）」实现：一个类别一本书，书内目录按编号排好。

BOOK_MAIN = "main"
BOOK_BASE = "base"
BOOK_METHOD = "method"
BOOK_REVIEW = "review"

BOOKS = {
    BOOK_MAIN: (None, None),  # 用 .env 里的 YUQUE_REPO
    BOOK_BASE: ("agent训练 · 基线", "bench-base"),
    BOOK_METHOD: ("agent训练 · 方法", "bench-method"),
    BOOK_REVIEW: ("agent训练 · 复盘", "bench-review"),
}

STRUCTURE = [
    (BOOK_MAIN, "00 索引", [("00-status", "00 · 当前状态与自查")]),
    (
        BOOK_MAIN,
        "10 训练进展",
        [("train-tsec", "10.1 TSec Benchmark"), ("train-vulhub", "10.2 vulhub 微靶场")],
    ),
    (
        BOOK_BASE,
        "20 评测基线",
        [("bench-matrix", "20.1 基准矩阵与接入状态"), ("papers", "20.2 论文结论")],
    ),
    (BOOK_METHOD, "30 方法论", [("method", "30.1 训练方法（五阶段飞轮）")]),
    (BOOK_REVIEW, "40 复盘", [("failures", "40.1 失败归因"), ("incidents", "40.2 事故与坑")]),
]


def build_docs(book: str = "") -> dict[str, tuple[str, str]]:
    rounds = {"tsec": td.load_rounds("tsec"), "vulhub": td.load_rounds("vulhub")}
    rounds = {k: v for k, v in rounds.items() if v}
    body = {
        "00-status": doc_status(rounds, book),
        "train-tsec": td.render_dataset("tsec", rounds.get("tsec", [])),
        "train-vulhub": td.render_dataset("vulhub", rounds.get("vulhub", [])),
        "bench-matrix": doc_bench_matrix(),
        "papers": doc_papers(),
        "method": doc_method(),
        "failures": doc_failures(),
        "incidents": doc_incidents(),
    }
    return {slug: (title, body[slug]) for _book, _group, items in STRUCTURE for slug, title in items}


def resolve_books(client: Yuque) -> dict[str, str]:
    """把每个类别解析成命名空间；缺的书现场建。"""
    login = client.repo.split("/")[0]
    namespaces = {BOOK_MAIN: client.repo}
    for key, (name, slug) in BOOKS.items():
        if key == BOOK_MAIN:
            continue
        status, data = client.get(f"/repos/{login}/{slug}")
        if status == 200:
            namespaces[key] = data["data"]["namespace"]
            continue
        status, data = client.post(
            f"/users/{login}/repos", {"name": name, "slug": slug, "public": 0}
        )
        if status not in (200, 201):
            raise RuntimeError(f"建书失败 {name}: {status} {data}")
        namespaces[key] = data["data"]["namespace"]
        print(f"新建书：{name}")
    return namespaces


def sync_toc(client: Yuque, namespace: str, wanted: list[tuple[str, str, int]]) -> None:
    """让这本书的目录正好是 wanted（slug/title/doc_id），顺序一致。"""
    nodes = client.get("/toc", namespace)[1].get("data", []) or []
    # 先把已经挂对的节点按顺序对上，剩下的空节点用来装新文档
    empty = [n["uuid"] for n in nodes if not n.get("doc_id")]
    by_doc = {n.get("doc_id"): n["uuid"] for n in nodes if n.get("doc_id")}
    current = [n.get("doc_id") for n in nodes if n.get("doc_id")]
    target = [doc_id for _slug, _title, doc_id in wanted]
    if current == target:
        return
    for _slug, _title, doc_id in wanted:
        if doc_id in by_doc:
            continue
        uuid = empty.pop(0) if empty else client.append_node(namespace)
        status, data = client.put(
            "/toc", {"action": "syncDoc", "toc": [{"uuid": uuid, "doc_id": doc_id}]}, namespace
        )
        if status != 200:
            print(f"  目录同步失败 {doc_id}: {status} {data}")


def push(client: Yuque) -> None:
    namespaces = resolve_books(client)
    per_book: dict[str, list[tuple[str, str, int]]] = {}
    keep: dict[str, set[str]] = {}
    for book, group, items in STRUCTURE:
        namespace = namespaces[book]
        for slug, title in items:
            action, doc_id = client.upsert(slug, title, pending[slug][1], namespace)
            per_book.setdefault(book, []).append((slug, title, doc_id))
            keep.setdefault(book, set()).add(slug)
            print(f"{action} [{group}] {title}（id={doc_id}）")
    for book, wanted in per_book.items():
        sync_toc(client, namespaces[book], wanted)
    cleanup(client, namespaces, keep)


def cleanup(client: Yuque, namespaces: dict[str, str], keep: dict[str, set[str]]) -> None:
    """主书里搬走/过期的文档删掉，避免同一篇在两处。"""
    namespace = namespaces[BOOK_MAIN]
    for doc in client.get("/docs", namespace)[1].get("data", []) or []:
        if doc["slug"] in keep.get(BOOK_MAIN, set()):
            continue
        status, _ = client._call(f"/docs/{doc['id']}", "DELETE", None, namespace)
        print(f"清理旧文档 {doc['slug']} -> {status}")


pending: dict[str, tuple[str, str]] = {}


def main() -> int:
    parser = argparse.ArgumentParser(description="按固定结构发布训练资料到语雀")
    parser.add_argument("--dry-run", action="store_true", help="只打印不推送")
    args = parser.parse_args()

    token, repo = td._env("YUQUE_TOKEN"), td._env("YUQUE_REPO")
    global pending
    pending = build_docs(repo)
    if args.dry_run:
        for slug, (title, body) in pending.items():
            print(f"--- {slug} | {title} | {len(body)} 字")
        return 0
    if not token or not repo:
        print("缺少 YUQUE_TOKEN / YUQUE_REPO")
        return 2
    push(Yuque(token, repo))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
