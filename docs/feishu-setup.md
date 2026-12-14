# 飞书（Feishu）发布配置：三步，约 3 分钟

语雀一直在 429（限流），所以训练文档改发到飞书知识库。飞书的写入需要「企业自建应用」凭证，
**读文档不需要**，但创建/更新文档必须有。

## 1. 建应用

打开 <https://open.feishu.cn/app> → **创建企业自建应用** → 名字随意（例如 `CTF Agent`）。

## 2. 加权限并发布

左侧 **权限管理** → 搜索并添加这四项：

| 权限码 | 用途 |
|---|---|
| `wiki:wiki` | 读/建知识库节点 |
| `docx:document` | 读写文档正文 |
| `drive:drive` | 云空间文件（知识库底层要用） |
| `docx:document:readonly` | 可选，便于排查 |

然后 **版本管理与发布** → 创建版本 → 申请发布（你自己是管理员的话，去 <https://feishu.cn/admin> 审批通过）。

## 3. 把应用加入知识库

打开你给的那个知识库（wiki）→ 右上角 **⋯ / 知识库设置** → **成员管理** → **添加成员** →
搜索应用名（`CTF Agent`）→ 权限选 **可编辑**。

> 不做这一步，API 会返回 `131006 permission denied`。这是最常见的坑。

## 4. 给我凭证

把 **App ID** 和 **App Secret**（应用详情页 → 凭证与基础信息）发我，或自己写进 `.env`：

```dotenv
FEISHU_APP_ID=cli_xxxxxxxxxxxxxxxx
FEISHU_APP_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

然后我跑：

```powershell
.\.venv\Scripts\python.exe scripts\feishu_publish.py --node C1GpwmvTeip7VvkK2opc3w9zn5e --check
```

`--check` 只验证凭证和节点定位，不写内容；确认没问题再 `--push` 发布。

## 已知限制（实现时注意）

- 飞书文档正文是 **block 结构**，不是 markdown：标题要用 `heading1/2/3`，表格退化成代码块，
  单次最多追加 50 个子块（脚本里按 40 分批）。
- 同一标题的节点会被复用并**覆盖**内容，不会重复创建。
- 应用权限变更后要**重新发布版本**才生效，只改权限不发布会一直 403。
