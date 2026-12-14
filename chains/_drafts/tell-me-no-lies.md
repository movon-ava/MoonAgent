---
name: draft/tell-me-no-lies
description: TODO 一句话说明「Tell Me No Lies」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 侦察, 4. 静态分析, 5. 其他, 6. 静态分析, 7. 其他, 8. 侦察, 9. 编写利用/脚本, 10. 侦察, 11. 编写利用/脚本, 12. 其他]
source: trace-Tell_Me_No_Lies-deepseek-flash-20261113-103600.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 12 个阶段、18 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `cd /challenge/distfiles && ls -la && file chall10 && checksec --file=chall10 2>/dev/null || true`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 侦察

动作：
- `cd /challenge/distfiles && strings -n 5 chall10 | head -80 && echo ---- && nm chall10 | head -50 && echo ---- && readelf -sW chall10 | grep `

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 静态分析

动作：
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 | sed -n '/<main>:/,/^$/p'`
- `cd /challenge/distfiles && objdump -s -j .rodata chall10`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 其他

动作：
- `cd /challenge/workspace && cp /challenge/distfiles/chall10 . && chmod +x chall10 && ./chall10; echo "exit=$?"`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 静态分析

动作：
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 | sed -n '/<build_required_token>:/,/<derive_root_seed>:/p'`
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 | sed -n '/<self_driven_decrypt>:/,/^$/p'; echo ======; objdump -d -M`
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 | sed -n '/<rotl32>:/,/<build_required_token>:/p'`
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 | sed -n '/<rc4_transform>:/,/<fnv1a32>:/p'`
- `cd /challenge/distfiles && objdump -d -M intel --section=.text chall10 > /challenge/workspace/dis.txt; sed -n '/<xtea_cbc_decrypt>:/,/<rolli`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 7. 其他

动作：
- `cd /challenge/workspace && sed -n '/<rolling_arx_decrypt>:/,/<self_driven_decrypt>:/p' dis.txt`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 8. 侦察

动作：
- `{"path": "/challenge/workspace/solve.py", "content": "M32 = 0xffffffff\n\ndef rotl32(x, r):\n    x &= M32\n    return ((x << r) | (x >> (32 `

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 9. 编写利用/脚本

动作：
- `cd /challenge/workspace && python3 solve.py`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 10. 侦察

动作：
- `cd /challenge/workspace && ls && python3 solve.py`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 11. 编写利用/脚本

动作：
- `cd /challenge/workspace && cp chall10 p10 && python3 - <<'EOF'`
- `{"flag": "moectf{…}", "evidence": "Python \u590d\u73b0 undo_permutation/RC4/XTEA-CBC/rolling-ARX \u56db\u5c42\u89e3\u5bc6\u5f97\u523`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 12. 其他

动作：
- `{"text": "chall10 (Tell Me No Lies, moectf): \u65e0\u8f93\u5165\u7a0b\u5e8f\uff0ctoken \u7531 encoded.0 xor 0x5a \u5f97 \"MOE-LEVEL-7-OPERAT`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
