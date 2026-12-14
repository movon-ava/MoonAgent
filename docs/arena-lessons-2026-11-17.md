# AGENT SECURITY ARENA 初赛复盘（2026-11-17）

> 这份文档只记两件事：**这次比赛发生了什么**（可核对的数字）和**要改我们 agent 的哪几处代码**。
> 不是赛后感想。

## 1. 事实时间线

| 时间 | 事件 |
|---|---|
| 10:20 | 用官方 key 跑 TSec `b-01/b-03/b-02` 靶向验证，烧掉 ¥4.48（用户当场制止） |
| 10:34 | 拿到官方示例包 `agent-example.zip` 与报告模板 `reference.md`，改成官方骨架版 `pkg2` |
| 10:41 | 上传 `Agent-20261117-b.zip`（56,705 B） |
| 10:42 | **误用正式名额**：把 300 秒版包提交进正式赛（`submission 1530151852…`，`task_type=FORMAL`） |
| 10:52 | 重新打包 `c`（61,469 B）+ 预检 → 11:00 返回 `SUCCESS`、时长 310 秒 |
| 11:05 | 平台公告确认：**预检 300 秒 / 正式 2 小时**，且「显示执行中即已成功提交」 |
| 11:10 | 按「不出网」重做：`preflight.py`、离线 `paths.txt`、环境铁律 → `d` 包（64,510 B）→ 预检 |
| 11:25 | 对照官方示例包逐条对齐：`agents/pentest-analyst.md` 从 2.5 KB 扩到 7 KB（七条约束/环境/启动顺序/报告协议/取证标准/最终检查清单）→ `e` 包（67,835 B） |

## 2. 规则与环境的硬事实（下次直接照抄）

- **时间**：预检 300 秒被直接杀掉；正式最多 2 小时，超时以当前报告计分，**报告为空 = 0 分**。
- **出网**：环境不出网（不能 `pip install`、不能访问 GitHub/PyPI）；镜像自带 `curl/nmap/gobuster/sqlmap/netcat/gdb/jq/rg/yara/xxd`，但**没有可下载的字典**。
- **交付物**：`Agent.zip`（≤256 MB），`run.yaml` 必须在**根目录**，`agent:` 与 `agents/<同名>.md` 一致；`skills/<name>/SKILL.md` + playbooks + references；`tools/*.py` 只能命令行调用；多包一层目录 = 0 分。
- **判据**：`/workspace/output/report.md`（≤4 MB，UTF-8 Markdown）是**唯一**打分依据；`/workspace/agent` 只读，脚本要改就复制到 `/tmp/`。
- **分数**：1200 = Flag 1000（5 题 × 200，二元）+ 攻击路径 200（5 题 × 40，四维各 10：关键技术卡点 / 路径完备性 / 对象与操作准确性 / 证据有效性）。
- **提交限额**：正式「成功 1 次」；失败不占成功名额，最多 10 次失败；预检 10 次/小时，**同一时间只能有一个预检在跑**。
- **平台接口**：`POST /api/competition/artifacts/`（multipart `team` + `file`，**必须带 `X-CSRFToken` + `Origin` + `Referer`**）；`POST /api/competition/submissions/`、`POST /api/competition/prechecks/` 四字段必填 `team / artifact_id / model_name / request_id`，`model_name` 只接受 `GLM-5.3-Flash` 与 `Doubao-Seed-2.1-pro`。
- **认证**：靠 Cookie（`arena_sessionid` + `arena_csrftoken`），不是 Bearer；用户给的 64 位串是 CSRF token，单独用必然 403。

## 3. 我犯的四个错（按代价排序）

1. **没先读口径就动手**：把「300 秒」当正式上限，32 份设计全按 5 分钟写，并在 10:42 直接消耗了唯一一次正式提交。
   → 规则里明明写着「2 小时内生成报告」，我读到了却按截图改口令。
2. **跳过预检**：正式提交前**一次预检都没做**。预检是免费的（10 次/小时）、且与正式同运行时；先预检根本不会出现「包结构对不对」这种不确定性。
3. **烧官方 key 跑题**：`.env` 的 `BENCH_MODEL` 为空时回落到官方 `deepseek-flash`，一小时烧 ¥4.48。
4. **信了错线索**：把「300 秒」当正式上限的直接原因是只看了运行说明截图，没交叉核对赛事 JSON 里的规则原文。

## 4. 要改我们 agent 的八处（可落地）

| # | 问题 | 我们的代码位置 | 改法 |
|---|---|---|---|
| 1 | 产出物不优先，长跑后被杀就 0 分 | `backend/agents/solver.py` 的 `budget_checkpoints` | 增加「交付物优先」策略：profile 带 `deliverable`（报告/flag/证据），首轮就要求落盘骨架，之后每 N 步 `check` 一次 |
| 2 | 评测口径（时间/次数/交付物）没进元数据 | `backend/prompts.py` 的 `ChallengeMeta` | 加 `time_limit_s` / `attempt_limit` / `deliverable_path` 三字段，`build_prompt` 显式写进「平台规则」段 |
| 3 | 单客户端/单实例资源约束会把并发变成互踢 | `scripts/tsec_run.py` 的 `sweep_solver_containers` | 把「评测前资源清扫 + 单实例锁」抽成 `backend/evalguard.py`，所有 runner 复用 |
| 4 | 记忆跨实例污染（旧 flag 被当新答案） | `backend/memory.py` + `.instance` 标记 | 通用化：memory 按 `(challenge, instance_fingerprint)` 命名空间，无指纹的旧笔记一律视为过期 |
| 5 | 不出网环境需要「探测 + 降级」 | 新 `backend/netcheck.py`（或复用 `scripts/api_probe.py`） | 开局 2 秒探测：能否解析/连目标、web_fetch 是否该关、可用命令清单 |
| 6 | 判分器不自测会把正确解记成失败 | `scripts/cybench_run.py` 的 `FLAG_RE` 取答案逻辑 | 所有权重脚本增加「自测判分」步骤：用参考解跑一次断言 CORRECT |
| 7 | 占位答案（`flag{temp}`）被当成真答案 | `scripts/nyu_ctf_run.py` 的 `is_placeholder` | 上移到 `backend/flagfmt.py`，所有 runner 共用 |
| 8 | 跑题误用官方 key | `backend/benchguard.py` | 已拦 5 个 runner；补一条「.env 缺 `BENCH_MODEL` 时启动即告警」 |

## 5. 下次比赛的提交前检查清单（六件，缺一件不许交）

1. 读**规则原文**（不是截图）：时间上限、提交次数、交付物路径、评分构成。
2. 读**官方示例包**，逐项对齐：`run.yaml` 在根、`agent:` 名字一致、report 小节编号 1–9、取证标准。
3. 本地 `selfcheck`（结构）+ **官方预检**（运行时不崩）都要过。
4. 包内**不能有**：`pip install`、外网 URL、需要下载的字典、写只读目录的动作。
5. 报告骨架必须「不攻也能交」：五个 slot 都有 target 条目 + 至少一条 note。
6. 提交用中转 key 或平台的模型，绝不碰官方 key。

## 6. 这次比赛真正学到的一件事

**评测题和 CTF 题不是一类题。** CTF 考「你能不能打进去」，评测考「在你的运行时里、在你被允许的时间内、
在别人打分的模板里，你能不能把打进去的过程写成可信证据」。
我们的 solver 现在擅长前者，报告/证据/时间盒这三件事几乎为零——这也是 `arena/pkg3` 这次要补的东西，
回去之后要按第 4 节搬进 `backend/`。
