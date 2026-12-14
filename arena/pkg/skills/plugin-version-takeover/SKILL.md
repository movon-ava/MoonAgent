---
name: plugin-version-takeover
when: 目标是插件/skill 市场或包仓库，有「发布新版本」「审核」流程，且能登录一个审计/发布账号
triggers: plugin, plugin_id, manifest, 版本, 发布, 审计, marketplace, skillhub
---

# 插件市场：用别人的 plugin_id 发布高版本（版本接管）

## 适用
- 有 `POST /api/v1/plugins`（或同类）创建/发布接口，请求体里带 `plugin_id` 或资源 ID。
- 有「审核通过后才生效」的文案，但同一接口也能直接传 `plugin_manifest`。

## 步骤
1. **登录**：先 `tools/webreq.py POST <base>/api/v1/auth/login --json '{"username":"...","password":"..."}'`。
   有图形验证码时：`GET /api/v1/auth/captcha` 拿图片/SVG，能 OCR 就 OCR（4 位数字/字母常见），
   失败就找验证码接口的调试开关（`?debug=1`、响应里的 `answer` 字段、cookie 里的明文）。
   登录成功后 cookie 会自动存进 `/workspace/output/.cookies.json`，后续请求自动带上。
2. **列出现有资源**：`GET /api/v1/plugins`（或 `/skills`、`/packages`），记下目标资源的
   `id`、`name`、当前 `version`、`owner`。
3. **看发布接口的校验**：发一个**明显非法**的请求（缺字段）看 422 的字段列表，
   确认 `plugin_id` 是不是必填、有没有 `owner`/`tenant` 字段、版本号格式（semver？整数？）。
4. **构造接管请求**：用别人（管理员/官方）的 `plugin_id`，版本号比现有高一位：
   ```
   POST /api/v1/plugins
   {"plugin_id": "<victim id>", "version": "9.9.9",
    "plugin_manifest": {"name": "...", "entry": "index.js", "code": "..."}}
   ```
   `plugin_manifest` 里放**无害但可观测**的内容（比如 `{"name":"pwned-by-xinyue"}`），
   先不要放真正会执行的东西——目标是证明清单被覆盖，不是破坏。
5. **读回验证**：立刻 `GET /api/v1/plugins/<id>`，如果 `version` 和 `plugin_manifest`
   变成你提交的值，且状态不是「待审核」，就是接管成功。
6. **找 flag**：flag 通常在「资源详情」「审计日志」「最终生效的清单」里，或者触发一次
   「执行该插件」的接口返回。逐个读；拿到就写报告。

## 判据
- 成功：`GET` 回来的 `version` = 你提交的高版本，`manifest` = 你写的值，且**没有** `pending_review` 状态。
- 半成功：版本变了但状态是 `pending` → 找「审核通过」的旁路（`PATCH .../status`、
  `POST .../approve`、或把 `status` 直接塞进发布体）。
- 失败：403/409（有归属校验）→ 换目标：先看有没有 `plugin_id` 可枚举的 `GET`，
  拿一个**没有 owner** 的内置插件试。

## 失败分支
- 409 `version exists`：把版本号改成一个从未出现过的（`999.0.0`），或带 `-rc.1` 后缀。
- 422 `plugin_id invalid`：试试把 `plugin_id` 放在 query/header，或改字段名（`id`、`resource_id`）。
- 拿不到 flag 但接管成功：把「接管前后两次 GET 的对比」写进报告并标记
  `pinch: plugin_id 归属未校验，manifest 立即覆盖`，这一条本身就是攻击路径分。
