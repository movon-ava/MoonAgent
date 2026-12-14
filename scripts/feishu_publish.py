"""把训练文档发布到飞书知识库（wiki）节点下。

用法：
    # 只检查凭证与知识库定位（不写任何内容）
    python scripts/feishu_publish.py --check

    # 把 docs/train 的四类内容发布到指定 wiki 节点下（每个类别一个父节点）
    python scripts/feishu_publish.py --node C1GpwmvTeip7VvkK2opc3w9zn5e --push

    # 先看会创建哪些文档、正文多长，不真正写
    python scripts/feishu_publish.py --node ... --plan

凭证走 .env 或环境变量：FEISHU_APP_ID / FEISHU_APP_SECRET。

飞书限制备忘（踩过的坑会记在这里）：
- 应用必须先被加入目标知识库，否则 wiki API 返回 131006（permission denied）。
- 文档正文不是 markdown，是 block 结构：一段一个 text block，标题用 heading1/2/3，
  代码/表格统一退化成 code 或 text block（block 数量多时要分批，单次 ≤50 个子块）。
- 每个 block 的子块有上限（文本类基本够用），超长的一段要按字数切。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://open.feishu.cn/open-apis"
BATCH = 40
MAX_TEXT = 1800


def env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    dotenv = ROOT / ".env"
    if dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key.strip() == name:
                return val.strip().strip('"').strip("'")
    return ""


class FeishuError(RuntimeError):
    pass


class Feishu:
    def __init__(self, app_id: str, app_secret: str, timeout: float = 20.0) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.client = httpx.Client(timeout=timeout)
        self._token = ""
        self._expires = 0.0

    def token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        r = self.client.post(
            f"{BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
        )
        data = r.json()
        if data.get("code") != 0:
            raise FeishuError(f"tenant_access_token 失败：{data}")
        self._token = data["tenant_access_token"]
        self._expires = time.time() + float(data.get("expire", 7200))
        return self._token

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        r = self.client.request(
            method,
            f"{BASE}{path}",
            headers={"Authorization": f"Bearer {self.token()}"},
            json=payload,
        )
        try:
            data = r.json()
        except Exception as exc:  # noqa: BLE001 - 网关可能返回 HTML
            raise FeishuError(
                f"{method} {path} 返回非 JSON（{r.status_code}）：{r.text[:200]}"
            ) from exc
        if data.get("code") not in (0, None):
            raise FeishuError(
                f"{method} {path} 失败：code={data.get('code')} msg={data.get('msg')}"
            )
        return data.get("data") or data

    def whoami(self) -> dict:
        return self.call("GET", "/tenant/tenant_info")

    def wiki_node(self, token: str) -> dict:
        return self.call("GET", f"/wiki/v2/spaces/get_node?token={token}&obj_type=wiki")

    def child_nodes(self, space_id: str, parent: str) -> list[dict]:
        out: list[dict] = []
        page = ""
        while True:
            path = f"/wiki/v2/spaces/{space_id}/nodes?parent_node_token={parent}&page_size=50"
            if page:
                path += f"&page_token={page}"
            data = self.call("GET", path)
            out.extend(data.get("items") or [])
            if not data.get("has_more"):
                return out
            page = data.get("page_token") or ""

    def create_node(self, space_id: str, parent: str, title: str) -> dict:
        return self.call(
            "POST",
            f"/wiki/v2/spaces/{space_id}/nodes",
            {
                "obj_type": "docx",
                "node_type": "origin",
                "title": title,
                "parent_node_token": parent,
            },
        )["node"]

    def doc_blocks(self, document_id: str) -> list[dict]:
        data = self.call("GET", f"/docx/v1/documents/{document_id}/blocks?page_size=500")
        return data.get("items") or []

    def append_blocks(self, document_id: str, blocks: list[dict]) -> None:
        for start in range(0, len(blocks), BATCH):
            chunk = blocks[start : start + BATCH]
            self.call(
                "POST",
                f"/docx/v1/documents/{document_id}/blocks/{document_id}/children",
                {"index": -1, "children": chunk},
            )

    def replace_blocks(self, document_id: str, blocks: list[dict]) -> None:
        existing = self.doc_blocks(document_id)
        kids = [b for b in existing if b.get("block_id") != document_id]
        parent_of = {b.get("block_id"): b.get("parent_id") for b in existing}
        root_kids = [b["block_id"] for b in kids if parent_of.get(b.get("block_id")) == document_id]
        if root_kids:
            self.call(
                "DELETE",
                f"/docx/v1/documents/{document_id}/blocks/{document_id}/children"
                f"?start_index=0&end_index={len(root_kids)}",
            )
        self.append_blocks(document_id, blocks)


def text_block(text: str, block_type: int = 2) -> dict:
    """block_type: 2=text, 3=head1, 4=head2, 5=head3, 12=bullet, 14=code."""
    key = {2: "text", 3: "heading1", 4: "heading2", 5: "heading3", 12: "bullet", 14: "code"}[
        block_type
    ]
    body = {"elements": [{"text_run": {"content": text}}], "style": {}}
    return {"block_type": block_type, key: body}


def markdown_to_blocks(markdown: str) -> list[dict]:
    blocks: list[dict] = []
    in_code = False
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            blocks.append(text_block(line or " ", 14))
            continue
        if not line.strip():
            continue
        if line.startswith("|"):
            blocks.append(text_block(line, 14))
            continue
        if line.startswith("### "):
            blocks.append(text_block(line[4:], 5))
        elif line.startswith("## "):
            blocks.append(text_block(line[3:], 4))
        elif line.startswith("# "):
            blocks.append(text_block(line[2:], 3))
        elif line.lstrip().startswith(("- ", "* ")):
            blocks.append(text_block(line.lstrip()[2:], 12))
        else:
            for piece in split_long(line):
                blocks.append(text_block(piece))
    return blocks


def split_long(text: str, limit: int = MAX_TEXT) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, buf = [], ""
    for sentence in text.replace("。", "。\n").splitlines():
        if len(buf) + len(sentence) + 1 > limit:
            out.append(buf.strip())
            buf = sentence
        else:
            buf += sentence + "\n"
    if buf.strip():
        out.append(buf.strip())
    return out or [text[:limit]]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", default="C1GpwmvTeip7VvkK2opc3w9zn5e", help="wiki 节点 token")
    parser.add_argument("--check", action="store_true", help="只验证凭证与节点定位")
    parser.add_argument("--plan", action="store_true", help="只打印将要创建的文档")
    parser.add_argument("--push", action="store_true", help="真正创建/覆盖文档")
    parser.add_argument("--docs", default="docs/train", help="要发布的 markdown 目录")
    args = parser.parse_args()

    app_id, app_secret = env("FEISHU_APP_ID"), env("FEISHU_APP_SECRET")
    if not (app_id and app_secret):
        print("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET：见 docs/feishu-setup.md")
        return 2

    fs = Feishu(app_id, app_secret)
    fs.token()
    node = fs.wiki_node(args.node)
    space_id = node["space_id"]
    parent = node["node_token"]
    print(f"知识库 space_id={space_id} parent={parent} title={node.get('title')}")

    files = sorted(Path(args.docs).glob("*.md"))
    pairs = [(f.stem, f.read_text(encoding="utf-8", errors="replace")) for f in files]
    print(f"待发布 {len(pairs)} 篇：" + ", ".join(name for name, _ in pairs))
    if args.check:
        return 0

    existing = {n["title"]: n for n in fs.child_nodes(space_id, parent)}
    for name, body in pairs:
        blocks = markdown_to_blocks(body)
        print(f"  {name}: {len(body)} 字符 -> {len(blocks)} 个块")
        if args.plan:
            continue
        node_row = existing.get(name)
        if node_row is None:
            node_row = fs.create_node(space_id, parent, name)
            print(f"    新建节点 {node_row['node_token']}")
        fs.replace_blocks(node_row["obj_token"], blocks)
        print("    已写入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
