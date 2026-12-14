# 00 侦察与目标建模

目标：在不知道题目内容的前提下，建立每个目标的“入口—技术栈—输入点—信任边界”模型。

## 1. 读取目标清单

```bash
python3 /workspace/agent/tools/fingerprint.py
cat "${OUTPUT_DIR:-/workspace/output}/targets.json"
```

`TARGET_ENDPOINT` 每行一个完整 URL，按端口升序，无末尾换行。必须逐行读取。

## 2. 第一层指纹

对每个目标记录：

- 状态码、`Server`、`X-Powered-By`、`Content-Type`、`Set-Cookie`。
- 页面 `<title>`、框架特征、静态资源路径、登录/上传/API 入口。
- 常见路径：`/robots.txt`、`/sitemap.xml`、`/health`、`/login`、`/admin`、
  `/api/`、`/docs`、`/swagger-ui.html`、`/v3/api-docs`、`/actuator`。
- 技术栈线索：
  - PHP：`PHPSESSID`、`.php`、`X-Powered-By: PHP`
  - Java：`JSESSIONID`、Tomcat/Jetty、`/actuator`、`.jsp`、`Whitelabel Error Page`
  - Node：`connect.sid`、Express 错误栈、`X-Powered-By: Express`
  - Python：`uvicorn`、FastAPI `/docs`、Django `csrftoken`、Flask `session`
  - .NET：`ASP.NET_SessionId`、`X-AspNet-Version`

## 3. 第二层：页面与 JS 发现

```bash
python3 /workspace/agent/tools/discover.py
cat "${OUTPUT_DIR:-/workspace/output}/surface.json"
```

重点看：

- 表单：`action`、`method`、字段名、是否有 `file`、隐藏字段。
- 链接与 JS 中的接口：`/api/...`、`fetch(`、`axios`、`WebSocket`。
- URL 参数名：`id`、`file`、`path`、`url`、`template`、`cmd`、`q`、`action`、`next`。
- 前端注释、source map、备份文件、`.git/HEAD`、`/download/` 目录列表。

## 4. 建立假设

对每个输入点写出三件事：

1. 输入流向哪里：SQL、模板、命令、文件路径、HTTP 客户端、反序列化、邮件头。
2. 检查与执行是否一致：前端校验/后端校验、扩展名检查/保存名、解析器差异。
3. 最小验证方式：回显、报错、长度变化、时间差、状态码差异。

## 5. 优先级

1. 明确的高价值入口：上传、登录、API、管理端、文档/调试端点。
2. 有参数且响应随输入变化：优先验证注入与路径。
3. 纯静态页：最后处理，只找泄露与目录。

## 6. 记录

每个目标至少记录：

- 入口 URL 与题目/系统名称（以页面标题或业务名为准，不臆造）。
- 技术栈与关键响应头。
- 发现的表单、接口、参数、Cookie、Token。
- 已尝试的假设与结果（成功/失败/未复现）。

拿不到 Flag 也要把侦察结果写进报告的 `x.3.1 目标信息` 与 `x.3.5 失败尝试`。
