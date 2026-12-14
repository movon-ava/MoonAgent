---
name: pwn/profile-card
description: 开打前先填六项事实卡片：架构、保护、动态行为、libc、输入点、可运行性
when_to_use: 拿到一个 pwn/二进制题，还没搞清楚保护与输入模型时
categories: [pwn]
keywords: [checksec, file, readelf, libc, aslr, 输入点, 栈溢出]
triggers: [ELF, checksec, canary, PIE, NX, libc, GOT]
verify: 六项都能引用一条真实命令输出；payload 的偏移与崩溃地址对得上
---
## 适用

任何二进制题的第一步。跳过这张卡片直接构造 payload，是「崩了三次才发现 canary 开着」的常见原因。

## 步骤

| 项 | 命令 | 要写下的事实 |
|---|---|---|
| ARCH | `file ./bin`、`readelf -h ./bin` | 32/64、小端、static 还是 dynamic |
| MITIGATION | `checksec --file=./bin`（无则 `readelf -l -d`） | canary / NX / PIE / RELRO 各是什么 |
| DYNAMIC | `./bin` 试跑 + `strace -f ./bin` | 是否 fork、监听端口、从 stdin 还是 socket 读 |
| LIBC | `ldd ./bin`、`readelf -s ./bin \| grep GLIBC` | libc 版本，题目是否附 `libc.so.6` |
| INPUT | `objdump -d` 看读入调用 | 输入点、长度上限、读几次 |
| RUNNABLE | 本地直接跑 | 缺 32 位库/glibc 不符时的替代跑法 |

## 判据

- 六项各有一条**命令输出**作为证据，写进 plan 的 EVIDENCE（不是「大概开了 NX」）。
- 第一次崩溃的地址能用 `cyclic_find` 对上某个偏移；对不上就是卡片有项写错了。
- 远程与本地 libc 一致（否则偏移对、偏移后的地址全错）。

## 失败分支

- 本地跑不起来（缺 `ld-linux.so.2` 或 glibc 不符）→ 用题目给的 libc 配 `patchelf --set-interpreter`，或直接在远程调试，不要卡在本地环境。
- `checksec` 不存在 → `readelf -l` 看 GNU_STACK（NX）、`readelf -d` 看 BIND_NOW（RELRO）、`readelf -s | grep stack_chk`（canary）。
- PIE + Full RELRO 且没有任何输出点 → 先找泄露（格式化字符串 / 越界读），别盲打覆盖 GOT。
- 服务是 fork 型（`fork` 后子进程处理输入）→ 断点/调试要跟子进程（`set follow-fork-mode child`）。
