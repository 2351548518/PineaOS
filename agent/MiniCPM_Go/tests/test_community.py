"""End-to-end loopback tests. Temporary accounts, SQLite files and extension library."""

from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
import community
import community_ui
import extensions
import hosts

BOARD = hosts.Host("松果 CAM", "board.invalid", "root", pin="SHA256:" + "X" * 43)


POST = {
    "title": "读书笔记",
    "summary": "整理关键问题",
    "prompt": "列出书中的观点和证据，并保留原文中的数字。",
}


class Panel(community_ui.CommunityUI):
    page = "测试"
    item = sync = None
    pos = 0
    sid = "21"

    def goto(self, name, item):
        self.page, self.item, self.pos = name, item, 0

    def library(self):
        return extensions.Library(None, self.sid)

    def run_async(self, op):
        op()

    def lab_action(self, name):
        self.page = "lab:" + name


class Local(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.folder.chmod(0o700)
        self.db = self.folder / "demo.db"
        self.server = community.server(self.db, 0)
        self.port = self.server.server_port
        self.invite = self.server.community.invite
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.community.close)
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def api(self, path, data=None, token="", status=200, raw=False, **extra):
        headers = {"Content-Type": "application/json", **extra}
        if token:
            headers["Authorization"] = "Bearer " + token
        conn = HTTPConnection("127.0.0.1", self.port, timeout=6)
        try:
            body = json.dumps(data).encode() if data is not None else None
            conn.request("POST" if body else "GET", path, body, headers)
            response = conn.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, content[:50])
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertNotIn(self.invite.encode(), content)
            self.assertNotIn(self.server.community.invite.encode(), content)
            return content.decode() if raw else json.loads(content)
        finally:
            conn.close()

    def register(self, name="演示"):
        return self.api(
            "/api/register",
            dict(name=name, password="Example-only-123", invite=self.server.community.invite),
        )["token"]

    def publish(self, token, post=POST):
        preview = self.api("/api/preview", post, token)
        return self.api("/api/publish", {"nonce": preview["nonce"], "confirm": True}, token)["id"]

    def test_account_pairing_and_board_publishing(self):
        token = self.register()
        code = self.api("/api/pair", {}, token)["code"]
        self.assertEqual(len(code), 12)
        self.assertTrue(code.isdecimal())
        with (
            patch.object(community_ui, "PORT", self.port),
            patch.object(extensions, "STATE", self.folder),
        ):
            screen = Panel()
            screen.claim(code)
            self.assertEqual(screen.paired()[0], "演示")
            paired = screen.paired()[1]
            self.api("/api/claim", dict(code=code), status=403)
            self.api("/api/pair", {}, paired, status=403)
            screen.library().create("联调模板", "核对标题。")
            screen.community_handle("community:account")
            screen.community_handle("community:select")
            screen.community_handle("community:choose-0")
            self.assertFalse(self.api("/api/feed")["items"])
            screen.community_handle("community:publish")
            self.assertEqual(self.api("/api/feed")["items"][0]["author"], "演示")
            screen.community_handle("community:refresh")
            screen.community_handle("community:read-0")
            self.assertEqual(screen.item["action"], "community:remove")
            screen.community_handle("community:remove")
            self.assertFalse(self.api("/api/feed")["items"])
            self.api("/api/logout", {}, token)
            self.api("/api/preview", POST, paired, status=401)

    def test_expired_or_replaced_codes_fail(self):
        token = self.register()
        first = self.api("/api/pair", {}, token)["code"]
        new = self.api("/api/pair", {}, token)["code"]
        self.api("/api/claim", dict(code=first), status=403)
        self.server.community.sessions[token]["pair_until"] = 0
        self.api("/api/claim", dict(code=new), status=403)

    def test_guest_and_origin_policy(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        with self.assertRaises(OSError):
            with community.server(self.db, self.port) as other:
                other.community.close()
        self.assertIn("文字社区", self.api("/", raw=True))
        self.assertIn("textContent", self.api("/app.js", raw=True))
        self.assertEqual(self.api("/api/health"), {"service": "pineacam-community", "version": 1})
        hosts.check_community(self.port)
        with (
            patch.object(hosts, "check_community", side_effect=ValueError),
            patch.object(hosts, "public_key") as key,
        ):
            with self.assertRaises(ValueError):
                hosts.prepare(BOARD, ROOT, "community")
            key.assert_not_called()
        self.assertEqual(self.api("/api/feed")["items"], [])
        self.api("/api/feed", Host="other.invalid", status=403)
        self.api("/api/feed", status=403, **{"Sec-Fetch-Site": "same-site"})
        self.api("/api/register", {}, Origin="https://invalid.example", status=403)
        self.api("/api/preview", POST, status=401)
        self.api("/api/invite", status=404)
        self.api("/api/withdraw", dict(id=1, confirm=True), status=401)
        self.api(
            "/api/register",
            dict(name="demo", password="Example-only-123", invite="bad"),
            status=403,
        )

    def test_account_persistence_and_logout(self):
        token = self.register()
        self.api("/api/logout", {}, token)
        self.api("/api/preview", POST, token, status=401)
        self.api("/api/login", dict(name="演示", password="Not-the-password"), status=401)
        self.assertNotIn(b"Example-only-123", self.db.read_bytes())
        other = community.Community(self.db)
        self.addCleanup(other.close)
        login = other.post("/api/login", dict(name="演示", password="Example-only-123"), "")
        self.assertNotEqual(token, login["token"])
        self.assertNotEqual(self.invite, other.invite)

    def test_explicit_preview_replay_scope_and_withdrawal(self):
        a = self.register()
        b = self.register("另一人")
        old = self.api("/api/preview", POST, a)
        new = self.api("/api/preview", dict(POST, prompt="新的文字"), a)
        self.assertFalse(self.api("/api/feed")["items"])
        self.api("/api/publish", dict(nonce=new["nonce"], confirm=1), a, status=400)
        self.api("/api/publish", dict(nonce=old["nonce"], confirm=True), a, status=409)
        req = dict(nonce=new["nonce"], confirm=True)
        self.api("/api/publish", req, b, status=409)
        post = self.api("/api/publish", req, a)
        self.api("/api/publish", req, a, status=409)
        (row,) = self.api("/api/feed")["items"]
        self.assertEqual(set(row), {"id", "author", "created", "title", "summary", "prompt"})
        self.assertEqual(row["prompt"], "新的文字")
        package = self.api("/api/file/" + str(post["id"]), raw=True)
        (card,) = extensions.preview_text(package)
        self.assertEqual(card["instruction"], row["prompt"])
        self.assertFalse(card["enabled"])
        req = dict(id=row["id"], confirm=True)
        self.api("/api/withdraw", req, b, status=403)
        self.api("/api/withdraw", req, a)
        self.api("/api/file/" + str(row["id"]), status=404)
        self.assertFalse(self.api("/api/feed")["items"])

    def test_oversize_secrets_and_unknown_fields(self):
        token = self.register()
        for prompt in (
            "password=demo",
            "sk-123456789000000",
            "x" * 4001,
            self.server.community.invite,
            token,
        ):
            self.api("/api/preview", dict(POST, prompt=prompt), token, status=400)
        self.api("/api/preview", dict(POST, file="unknown"), token, status=400)
        self.api("/api/preview", dict(POST, prompt="x" * 34000), token, status=413)
        self.assertFalse(self.api("/api/feed")["items"])

    def test_board_review_and_disabled_import(self):
        token = self.register()
        for k in range(9):
            self.publish(token, dict(POST, title=f"插件 {k}"))
        with (
            patch.object(community_ui, "PORT", self.port),
            patch.object(extensions, "STATE", self.folder),
        ):
            board = Panel()
            self.assertTrue(board.community_handle("community:home"))
            board.community_handle("community:refresh")
            self.assertEqual(len(board.item["rows"]), 8)
            board.community_handle("community:older")
            self.assertEqual(board.item["rows"][0]["name"], "插件 0")
            board.community_handle("community:newer")
            self.assertEqual(board.item["half"], 1)
            board.community_handle("community:prev")
            board.community_handle("community:read-0")
            self.assertIn(POST["prompt"], board.item["body"])
            board.sid = "22"
            with self.assertRaises(ValueError):
                board.community_handle("community:install")
            board.sid = "21"
            board.community_handle("community:install")
            (imported,) = [row for row in board.library().catalog() if not row["builtin"]]
            self.assertEqual(imported["name"], "插件 8")
            self.assertFalse(imported["enabled"])
            board.community_handle("back")
            self.assertEqual(board.page, "lab:more")

    def test_tunnel_is_pinned_loopback_only_and_explicit(self):
        with self.assertRaises(ValueError):
            hosts.command(ROOT, hosts.Host("test", "demo.invalid", "user"), "community")
        args = hosts.command(ROOT, BOARD, "community", ROOT / "fixture")
        self.assertEqual(
            args[-6:], ["-N", "-T", "-R", "127.0.0.1:18789:127.0.0.1:18789", "--", BOARD.host]
        )
        for option in ("ExitOnForwardFailure=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no"):
            self.assertIn(option, args)
        self.assertNotIn("ClearAllForwardings=yes", args)
        self.assertNotIn("-R", hosts.command(ROOT, BOARD, "shell", ROOT / "fixture"))


if __name__ == "__main__":
    unittest.main()
