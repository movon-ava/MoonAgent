---
name: re/toolchain-truth
description: 反编译前先探测本机有没有 Ghidra/r2ghidra，按探测结果选路子
when_to_use: 准备反编译（ghidra/pyghidra/r2 pdg）或准备花时间装工具之前
categories: [re, pwn]
keywords: [ghidra, pyghidra, r2ghidra, pdg, decompile, 反编译]
triggers: [ghidra, pyghidra, r2ghidra, pdg]
verify: 对同一个二进制跑下面两条探测命令；任一给出"没有"的信号就改走兜底路线，不再尝试安装
source: 本机 ctf-sandbox 镜像内实测的两条探测命令 + 决策规则
confidence: verified
last_verified: 2026-11-19
---
## 适用

RE/pwn 题准备反编译、或准备「先把 Ghidra 装上」之前。本机的工具状态会随镜像重建变化，唯一权威是当场探测，不是记忆里的版本号或别人的笔记。

## 步骤

```bash
# 1) 有没有可用的 Ghidra 系反编译器（pdg 是 r2ghidra 的入口）
r2 -q -c 'pdg' ./bin 2>&1 | grep -qi 'r2pm -ci r2ghidra' && echo NO_R2GHIDRA
# 2) 有没有 Ghidra 本体（pyghidra 包能 import ≠ 装了本体）
find / -maxdepth 4 -iname '*ghidra*' 2>/dev/null | head
```

## 判据

- 出现 `NO_R2GHIDRA`，或第 2 条输出为空 → 走兜底：`r2 -A` 后 `afl`/`pdf`/`pdc`、`objdump -d -M intel`、`gdb` 反汇编、`capstone`，或者干脆动态跑。
- 两条都给出「有」的信号 → 才值得走 Ghidra 路线。

## 失败分支

- `pdg` 只回一行 `r2pm -ci r2ghidra` 提示、退出码仍是 0：那是失败，不是伪代码。退出码不能当成功判据，要 `2>&1` 看文本。
- `import pyghidra` 成功、`open_program()` 抛 `GHIDRA_INSTALL_DIR`：包装好了但本体不在，别在这条路上补环境。
- 不要为装 Ghidra 再花一步：即使能联网，代价也远大于 `pdc`/`objdump` 的收益。
