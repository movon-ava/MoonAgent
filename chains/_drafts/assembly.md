---
name: draft/assembly
description: TODO 一句话说明「Assembly」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 侦察, 4. 编写利用/脚本, 5. 验证与提交]
source: trace-Assembly-deepseek-flash-20261113-103255.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 5 个阶段、5 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `cat /challenge/distfiles/chall2.txt; echo "---"; file /challenge/distfiles/chall2.txt; wc -c /challenge/distfiles/chall2.txt`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 侦察

动作：
- `python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 编写利用/脚本

动作：
- `python3 - <<'EOF'`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 验证与提交

动作：
- `{"flag": "moectf{…}", "evidence": "\u6a21\u62df /challenge/distfiles/chall2.txt \u6c47\u7f16\uff1a\u5148\u590d\u5236 byte_404000 \u7`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
