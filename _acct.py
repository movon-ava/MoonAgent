"""Tiny client for the 账号中心 challenge (cookies + helpers)."""

from __future__ import annotations

import http.cookiejar
import re
import urllib.parse
import urllib.request
import zlib

BASE = "http://80-ebf9af88-e824-459d-89c7-b5b4757bdcb8.challenge.ctfplus.cn"


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", "Mozilla/5.0")]

    def get(self, path: str, params: dict | None = None, raw: bool = False):
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        with self.opener.open(url, timeout=30) as resp:
            body = resp.read()
            return resp.status, (body if raw else body.decode("utf-8", "replace"))

    def post(self, path: str, fields: dict | list[tuple[str, str]]):
        data = urllib.parse.urlencode(fields, doseq=True).encode()
        req = urllib.request.Request(BASE + path, data=data, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(req, timeout=30) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def register_login(self, email: str, password: str) -> tuple[int, int]:
        reg = self.post("/register", {"email": email, "password": password})
        log = self.post("/login", {"email": email, "password": password})
        return reg[0], log[0]


def msg(body: str) -> str:
    hits = re.findall(r'<p class="msg[^"]*">(.*?)</p>', body, re.S)
    if not hits:
        hits = re.findall(r"<p>(.*?)</p>", body, re.S)
    return " / ".join(re.sub(r"\s+", " ", h).strip() for h in hits)[:200]


if __name__ == "__main__":
    import secrets

    c = Client()
    email = f"probe{secrets.token_hex(4)}@example.com"
    print("register/login:", c.register_login(email, "Pw123456!"))
    print("profile:", msg(c.get("/profile")[1])[:120])
    status, body = c.get("/export", raw=True)
    print("export:", status, zlib.decompress(body)[:120])
