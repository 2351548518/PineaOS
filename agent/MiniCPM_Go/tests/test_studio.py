from pathlib import Path
import os, sys, tempfile, unittest, json
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel
from pet import Pet
import background, extensions, console, media_diag


class StudioTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for mod, key in ((background, "UI"), (extensions, "STATE"), (background, "TALK")):
            p = patch.object(mod, key, self.root if key != "TALK" else self.root / "talk.json")
            p.start()
            self.addCleanup(p.stop)
        self.sent = []

        def go(route, **args):
            if route == "timeline":
                return dict(session=dict(id="1", name="演示"), key="yes", jobs=[], events=[])
            if route == "tasks" and args.get("op") == "add":
                self.sent.append(args)
                return {"id": "7"}
            if route == "tasks":
                return {"jobs": []}
            if route == "files":
                return {"files": []}
            raise AssertionError(route)

        self.p = p = Panel(go)
        p.pet = Pet(self.root / "pet.json")
        p.render()
        p.handle("功能")
        p.render()
        p.tap(552, 429)
        self.assertEqual(p.page, "扩展中心")

    def check(self):
        p = self.p
        im = p.render()
        self.assertEqual(im.size, (640, 480))
        self.assertNotIn((20, 250, 310, 332), [xy for xy, _ in p.actions], p.page)
        for (l, t, r, b), key in p.actions:
            self.assertTrue(0 <= l < r <= 640 and 0 <= t < b <= 480, (p.page, key))

    def test_all_cards(self):
        p = self.p
        for i, name in enumerate(
            (
                "智能团队",
                "插件市场",
                "社区精选",
                "导入与分享",
                "悬浮读屏",
                "终端启动",
                "SSH 主机",
                "设备检测",
                "快捷",
            )
        ):
            p.handle("lab:home")
            self.check()
            p.tap(79 + 205 * (i % 3), 123 + 131 * (i // 3))
            self.assertEqual(p.page, name)
            if name != "快捷":
                self.check()
        self.assertFalse(self.sent)

    def test_team(self):
        p = self.p
        p.input_text = "不应随团队请求发送"
        p.handle("lab:teams")
        self.check()
        p.tap(80, 103)
        self.check()
        p.tap(401, 430)
        self.check()
        p.input_text = "6×7 等于多少"
        p.handle("send")
        self.check()
        self.assertFalse(self.sent)
        self.assertEqual(p.page, "详情")
        p.tap(200, 353)
        self.assertEqual(p.page, "任务")
        self.assertEqual(len(self.sent), 1)
        job = self.sent[0]
        self.assertEqual(job["extension"], "yes")
        self.assertNotIn("不应随", job["text"])
        self.assertEqual(p.input_text, "不应随团队请求发送")
        self.assertIn("6×7", p.label(dict(job, id="7", verify="2")))

    def test_community_and_custom(self):
        p = self.p
        p.handle("lab:community")
        self.check()
        p.tap(50, 90)
        self.check()
        self.assertEqual(p.page, "安装预览")
        p.tap(521, 422)
        self.check()
        self.assertFalse(p.item["row"]["enabled"])
        p.handle("lab:enable")
        self.assertTrue(p.item["row"]["enabled"])
        p.handle("lab:create")
        self.check()
        p.tap(60, 190)
        for text in ("编辑团队", "提供一个短标题"):
            self.check()
            p.input_text = text
            p.handle("send")
        self.assertEqual(p.page, "插件详情")
        self.assertEqual(p.item["row"]["mode"], "pipeline")
        self.assertFalse(self.sent)

    def test_overlay(self):
        p = self.p
        p.handle("lab:lens")
        self.check()
        p.tap(560, 112)
        self.assertTrue(Pet(self.root / "pet.json").data["overlay"])
        p.tap(174, 271)
        p.input_text = "定位返回按钮"
        p.handle("send")
        self.assertEqual(p.item["goal"], "定位返回按钮")
        self.assertFalse(self.sent)

    def test_host_and_secret(self):
        p = self.p
        p.handle("lab:addhost")
        p.input_text = "operator@lab.local:2222"
        p.handle("send")
        self.check()
        p.tap(44, 105)
        self.assertEqual(p.item["target"], "operator@lab.local:2222")
        with patch("console.Console") as ctor:
            sh = ctor.return_value
            sh.lines.return_value = ["test"]
            sh.remote = p.item["target"]
            p.handle("lab:start")
            self.check()
            p.handle("lab:secret")
            p.input_text = "xyz-secret"
            with patch.object(p, "text", wraps=p.text) as draw:
                self.check()
                self.assertNotIn("xyz-secret", str(draw.call_args_list))
            p.handle("send")
            sh.write.assert_called_once_with("xyz-secret\r")
            self.assertFalse(self.sent)
            self.assertNotIn("xyz-secret", p.input_text)
            p.handle("lab:close")
            sh.close.assert_called_once()

    def test_sftp(self):
        p = self.p
        p.lab_action("connect", "operator@lab.local:2222")
        self.check()
        with patch("console.Console") as ctor:
            ctor.return_value.lines.return_value = []
            ctor.return_value.remote = p.item["target"]
            p.tap(321, 423)
            ctor.assert_called_once_with("operator@lab.local:2222", sftp=True)
            self.check()
            self.assertFalse(self.sent)
        args = console.command("demo", "operator@lab.local:2222", True)
        self.assertIn("/usr/bin/sftp", args)
        self.assertIn("StrictHostKeyChecking=ask", args)
        self.assertEqual(args[-4:], ["-P", "2222", "--", "operator@lab.local"])
        self.assertRaises(ValueError, console.command, "demo", "", True)
        self.assertRaises(ValueError, console.command, "demo", "me@host:22/../../etc", True)

    def test_commands(self):
        args = console.command("demo")
        self.assertIn("DynamicUser=yes", args)
        self.assertIn("PrivateDevices=yes", args)
        self.assertIn("/bin/bash", args)
        for addr in (
            "-c evil",
            "bob@a/b",
            "x@b:0",
            "a@b\nfoo",
            "a@-oX",
            "x:pass@server",
            "a@b:99999",
        ):
            self.assertRaises(ValueError, console.command, "demo", addr)
        self.assertIn("StrictHostKeyChecking=ask", console.command("demo", "bob@host"))
        self.assertEqual(console.endpoint("bob@host"), ("bob@host", "22"))

    def test_duplex_status_does_not_start_capture(self):
        with patch("duplex.bind", side_effect=OSError), patch("live.DeviceMedia") as media:
            self.p.lab_action("audio")
            self.check()
            self.assertIn("暂不支持同时说话", self.p.item["body"])
            media.assert_not_called()
        with patch("duplex.bind", return_value=object()):
            self.p.lab_action("audio")
            self.assertIn("已安装", self.p.item["body"])
        self.p.live = Mock(media=Mock(duplex=None))
        self.p.lab_action("audio")
        self.assertIn("兼容模式", self.p.item["body"])
        self.p.live.media.duplex = object()
        self.p.lab_action("audio")
        self.assertIn("正在使用双工", self.p.item["body"])

    def test_audio_offline(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("requires numpy")
        tone = media_diag.signal()
        a = np.frombuffer(tone, "<i2")
        b = np.interp(np.arange(0, len(a), 1.5), np.arange(len(a)), a)
        raw = np.zeros(32000, dtype="<i2")
        raw[8320 : 8320 + len(b)] = b
        self.assertIn("70 ms", media_diag.report(raw.tobytes(), tone, 0.45))
        self.assertIn("未检测", media_diag.report(bytes(64000), tone, 0.45))
        self.assertLessEqual(abs(a).max(), 1000)
        noise = np.random.default_rng(937).normal(0, 500, 32000).astype("<i2")
        self.assertIn("未检测", media_diag.report(noise.tobytes(), tone, 0.45))

    def test_sensor_requires_tap(self):
        p = self.p
        p.handle("lab:devices")
        self.check()
        with patch("media_diag.measure") as measure:
            p.tap(420, 397)
            self.check()
            self.assertEqual(p.page, "详情")
            p.handle("back")
            measure.assert_not_called()
            self.assertEqual(p.page, "设备检测")
