# REVERSE 方向经验清单

> 工具可用性（2026-11-19 在 ctf-sandbox 镜像内实测，不是推定）：
> `gdb`/`objdump`/`readelf`/`nm`/`strings`/`strace`/`ltrace`/`qemu-x86_64`/`socat`/
> `gcc`/`checksec` 都有；`python3` 里 `angr 9.2.213`、`capstone`、`z3`、`unicorn` 可导入；
> `r2` 是 6.2.5 但**没有 r2ghidra 插件**（`pdg` 报 need to install r2pm r2ghidra），只有 `pdc`；
> `pyghidra 3.2.0` 能 `import`，但**镜像里没有 Ghidra 本体**，`open_program()` 必抛
> `ValueError: GHIDRA_INSTALL_DIR`；`/usr/share/wordlists` 不存在，`ffuf`/`gobuster`/`wfuzz` 未安装
> （只有 `dirb`）。容器是 x86_64，`uname -m` 可验。

## 静态
- `file`、`strings -n 8`（先找 flag 格式、错误提示、算法名如 AES/RSA/base64）。
- `rabin2 -I`（radare2）、`objdump -d -M intel`；需要反编译时用 `r2 -c 'pdc'`（伪 C，质量一般）或把反汇编喂给 Python 手工翻译——**不要**指望 Ghidra。
- 先找 `main`/入口：`rabin2 -e`，Go 程序看 `runtime.main`，Java 用 `cfr` 反编译。

## 动态
- `ltrace`/`strace` 看库调用与文件访问。
- `gdb` 断在 `strcmp`/`memcmp`/`puts`，对比输入与期望。
- 反调试：`ptrace(PTRACE_TRACEME)`、`/proc/self/status` 检查，用 `LD_PRELOAD` 或 patch 跳过。

## 常见套路
1. 逐字节比较：爆破脚本按字符试（时间差或返回值）。
2. 自写加密/VM：先反汇编成伪代码，再逐指令翻译成 Python，用给定输入验证。
3. 花指令/混淆：`capstone` 逐条反汇编，跳过 `junk` 字节。
4. PyInstaller/pyc：`pyinstxtractor` 解包，`uncompyle6`/`decompyle3` 或 `pycdc`。
5. Android：`jadx` / `apktool`，so 用 `r2`（无 Ghidra）。

## 提交前
- 用原程序验证：输入 flag 得到 "correct"，把这条输出作为 `evidence`。
- 环境是 x86_64，本地能直接跑题目二进制；跑不起来先 `file`/`readelf -h` 看架构与动态链接器，不要假定架构不符。
