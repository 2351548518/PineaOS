"""Real 640x480 Panel, temporary catalog and an in-memory community transport."""

import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import background
import community_ui as ui
import extensions
from panel import Panel


class BoardUI(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.tmp.chmod(0o700)
        self.api = []
        self.active = False
        self.code = f"{secrets.randbelow(10**12):012d}"
        self.token = secrets.token_urlsafe(32)
        self.sid = "1"
        self.fetch = []
        for module, key, value in (
            (extensions, "STATE", self.tmp),
            (background, "UI", self.tmp),
            (background, "TALK", self.tmp / "talk.json"),
            (ui, "post", self.post),
            (ui, "fetch", lambda _: (self.fetch, 0)),
        ):
            p = patch.object(module, key, value)
            p.start()
            self.addCleanup(p.stop)
        self.p = Panel(lambda route, **kwargs: {"session": {"id": self.sid}})
        self.p.sid = self.sid
        self.p.input_text = "保留这段草稿"
        self.p.handle("lab:home")

    def post(self, path, body, token=""):
        self.api.append(path)
        if path == "claim":
            if body != {"code": self.code}:
                raise ValueError("配对参数错误")
            self.active = True
            return dict(name="本地演示", token=self.token)
        if not self.active or token != self.token:
            raise ui.AccountExpired("登录已失效，请重新配对")
        if path == "logout":
            self.active = False
            return {"ok": True}
        if path == "preview":
            self.preview = body
            return dict(body, author="本地演示", nonce="fixture")
        if path == "publish" and body == dict(nonce="fixture", confirm=True):
            return {"id": 9}
        if path == "withdraw" and body == dict(id=9, confirm=True):
            return {"ok": True}
        raise ValueError("未授权的模拟操作")

    def show(self, page):
        p = self.p
        self.assertEqual(p.page, page)
        self.assertEqual(p.render().size, (640, 480))
        self.assertNotIn((20, 250, 310, 332), [xy for xy, _ in p.actions])
        for (x, y, r, b), key in p.actions:
            self.assertTrue(0 <= x < r <= 640 and 0 <= y < b <= 480, key)
        return [key for _, key in p.actions]

    def done(self):
        self.assertIsNotNone(self.p.sync)
        self.p.sync.join(3)
        self.assertTrue(self.p.studio_poll(time.monotonic()))
        self.p.banner = ""

    def enter(self):
        p = self.p
        self.show("扩展中心")
        p.tap(242, 34)
        self.show("进阶工具")
        p.tap(138, 271)
        self.show(ui.PAGE)
        p.tap(241, 27)
        self.show("社区账号")
        p.tap(280, 401)
        self.show("键入")
        self.assertEqual(p.language, "123")
        self.assertTrue(p.item["private"])
        for digit in self.code:
            p.handle(("type", digit))
        shown = []
        original = p.text

        def record(x, y, value, *args, **kw):
            shown.append(str(value))
            original(x, y, value, *args, **kw)

        with patch.object(p, "text", record):
            self.show("键入")
        self.assertTrue(any("•" * 12 in v for v in shown))
        self.assertFalse(any(self.code in v for v in shown))
        p.tap(488, 432)
        self.done()
        self.assertIn("community:select", self.show("社区账号"))
        self.assertEqual(p.input_text, "保留这段草稿")
        self.assertTrue(p.paired()[1] == self.token)

    def test_long_publication_withdraw_and_logout(self):
        self.enter()
        p = self.p
        text = "实验记录" * 998 + "核对结束"
        p.library().create("实验模板", text)
        p.tap(435, 398)
        self.show("选择发布")
        p.tap(123, 92)
        self.show("详情")
        self.assertIn("未登录访客", p.item["body"])
        self.assertEqual(self.api, ["claim"])
        while p.item["_wrap"][1]:
            p.tap(547, 443)
            self.show("详情")
            self.assertLess(p.pos, 60)
        self.assertIn("核对结束", "".join(p.item["_wrap"][0]))
        self.assertEqual(self.api, ["claim"])
        p.tap(157, 360)
        self.done()
        self.assertEqual(self.api, ["claim", "preview", "publish"])
        self.assertEqual(self.preview["prompt"], text)
        self.fetch = [
            dict(
                source="本地演示",
                name="已发布模板",
                post_id=9,
                description="说明",
                instruction=text,
            )
        ]
        p.handle("community:refresh")
        self.done()
        self.show(ui.PAGE)
        p.tap(125, 102)
        self.assertIn("community:remove", self.show("详情"))
        p.tap(136, 361)
        self.done()
        p.handle("community:account")
        self.show("社区账号")
        p.tap(147, 409)
        self.assertIsNone(p.paired())
        self.done()
        self.assertFalse(self.active)
        self.assertEqual(self.api[-2:], ["withdraw", "logout"])
        self.assertIn("community:pair", self.show("社区账号"))
        self.assertFalse(
            any(self.token.encode() in f.read_bytes() for f in self.tmp.iterdir() if f.is_file())
        )

    def test_live_and_background_never_expose_pairing(self):
        p = self.p
        for active, remaining, key in ((True, 0, "stop"), (False, 40, "end-bg")):
            p.live = SimpleNamespace(active=active, video=True)
            with patch.object(background, "remaining", return_value=remaining):
                p.handle("lab:home")
                actions = self.show("扩展中心")
                self.assertNotIn("lab:more", actions)
                self.assertIn(key, actions)
                p.handle("community:home")
                actions = self.show(ui.PAGE)
                self.assertNotIn("community:account", actions)
                self.assertIn(key, actions)
                p.handle("community:account")
                self.assertNotIn("community:pair", self.show("社区账号"))
                self.assertRaises(ValueError, p.handle, "community:pair")
                self.assertRaises(ValueError, p.claim, self.code)
                self.assertEqual(p.tap(320, 34), key)
        self.assertEqual(self.api, [])

    def test_revoked_session_and_cancelled_preview(self):
        self.enter()
        p = self.p
        p.library().create("整理", "整理本次记录")
        for key in ("community:select", "community:choose-0", "back"):
            p.handle(key)
        self.show("社区账号")
        self.assertEqual(self.api, ["claim"])
        self.active = False
        for key in ("community:select", "community:choose-0", "community:publish"):
            p.handle(key)
        self.done()
        self.assertEqual(self.api, ["claim", "preview"])
        self.assertIsNone(p.paired())
        p.handle("community:account")
        self.assertIn("community:pair", self.show("社区账号"))

    def test_offline_device_logout_still_clears_local_state(self):
        self.enter()
        with patch.object(ui, "post", side_effect=ValueError("连接中断")):
            self.p.handle("community:logout")
            self.done()
        self.assertIsNone(self.p.paired())
        self.assertIn("本机已退出", self.p.lab_outcome[1])
        self.assertIn("电脑端未确认", self.p.lab_outcome[1])


if __name__ == "__main__":
    unittest.main()
