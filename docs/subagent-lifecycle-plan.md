# 结论摘要

- **改小**：不把“四个固定 ID”当永久名册，改为“每角色一个当前槽位 + 可追溯换届”。  
- **采纳**：审核与监督分开。前者审方案，后者监控运行，独立性要求不同。现有职责也已明确分离（`AGENTS.md:38-41`）。
- **采纳**：实现 `scripts/agent_registry.py` 和 `logs/agents.json`，提供登记、复用、退休、审计四类命令。
- **砍掉**：“无框架 hook 仍能绝对阻止新建”的承诺。仓库脚本只能增加摩擦并事后发现，无法拦截宿主直接创建 agent。
- **采纳**：默认单任务 2M tokens、单日 8M；监督长任务经登记可放宽至 4M。事故中单任务曾达 15.6M、两日约 62M，必须硬降（`AGENTS.md:47-49`）。

# 制度与工具

## 1. 角色与隔离

保留四类角色：`extractor`、`reviewer`、`researcher`、`supervisor`。审核者不得审核自己的提炼结果，已有规则要求两者使用不同 agent（`AGENTS.md:31-32`）。

名册记录：

```json
{"role":"reviewer","agent_id":"…","generation":2,"status":"inactive",
 "project":null,"tokens_today":0,"context_tokens":0}
```

每次任务使用独立 `project_key` 和项目胶囊；交接消息声明“除列出的共享规则外，旧项目结论不得作为证据”。仓库已有跨题 memory 污染实例（`docs/SESSION-HANDOFF.md:61`），因此不能仅依赖 agent 自觉切换。

## 2. 复用协议

`send_message` 必须包含：

```text
task_id / project_key / role / objective / deliverables
acceptance / context_delta(文件:行) / old_context=ignore|reuse
known_conflicts / token_budget / deadline
```

满足任一条件即退休并替换槽位 ID：

- `context_tokens / context_limit >= 70%`；
- 新旧结论冲突，且一次澄清后仍未显式消解；
- 连续两次引用旧项目事实；
- 无法复述本任务验收标准。

替换时登记 `replaces`、原因和摘要；禁止同角色旧、新 agent 同时处于可分配状态。

## 3. 最小强制机制

**改小**：建立“可审计门禁”，不宣称宿主级强制。

```powershell
python scripts/agent_registry.py assign --role reviewer --project pwn
python scripts/agent_registry.py spawn-request --role reviewer --reason context_full
python scripts/agent_registry.py audit
```

`assign` 默认返回现有 ID；只有退休条件和证据齐全时才生成一次性 `spawn_permit`。任务收尾必须执行 `audit`，否则测试失败。这样偷懒新开仍可能发生，但会留下“无 permit、重复槽位或缺失登记”的失败记录。现有纯文档要求已被实际绕过（`AGENTS.md:23-30,43-49`），不能继续只加清单。

## 4. 成本与重叠检测

- 单任务：预警 1.5M，停止 2M；监督任务批准后停止 4M。
- 单日总量：预警 6M，停止 8M；超限后仅允许交接、审核和关闭。
- 重叠规则：同一角色存在两个未退休槽位，直接失败；72 小时内同角色任务标题字符三元组 Jaccard ≥ 0.45，且 `project_key` 相同或为空，标记疑似重复。

# 验收测试

1. `assign reviewer` 两次，断言返回同一 `agent_id`。
2. 无退休证据执行 `spawn-request`，断言非零退出。
3. 构造三个 active 槽位，`audit` 断言报告并发超限；现行上限为 2（`AGENTS.md:45-46`）。
4. 累计任务超过 2M 或日累计超过 8M，断言拒绝继续分配。
5. 写入两个近似“审核 pwn harness”任务，断言重叠检测命中；四角色正常复用样例必须全部通过。
