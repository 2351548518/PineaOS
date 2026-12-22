"""Same approval UI as the board, only synthetic input and no device access."""

from pathlib import Path
import os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_screen
import observe
import background


class VisualTask(unittest.TestCase):
    def setUp(self):
        ui = test_screen.Screen()
        ui.setUp()
        self.addCleanup(ui.doCleanups)
        self.p = ui.ui
        self.p.gesture_review("mode")

    def test_scope(self):
        p = self.p
        p.render()
        p.tap(512, 85)
        p.input_text = "请查看下一个项目是否为视觉识别"
        p.handle("send")
        self.assertEqual(p.page, "详情")
        self.assertIn("MAP", p.item["body"])
        self.assertIn("最多 3 帧", p.item["body"])
        p.render()
        if not p.item["at_end"]:
            self.assertRaises(ValueError, p.handle, "center:vision-run")
            p.tap(180, 360)
            p.render()
        self.assertTrue(p.item["at_end"])
        p.background_seconds = 9
        self.assertRaises(ValueError, p.handle, "center:vision-run")
        p.background_seconds = 0
        self.assertEqual(p.tap(180, 360), "gesture:benchmark")
        self.assertIn("视觉识别", p.item["confirmed_visual"])

    def test_reject_duplicate_key(self):
        with self.assertRaises(ValueError):
            observe.decision('{"select":2,"select":1,"evidence":"已看到"}', {1: [2, 3]})

    def test_scope_is_offline_unless_explicit(self):
        with patch.object(background.subprocess, "run") as call:
            call.return_value.returncode = 0
            background.start_gesture("benchmark", [[58, 448], [24, 24]])
            args = call.call_args.args[0]
            self.assertIn("PrivateNetwork=yes", args)
            self.assertIn("DeviceAllow=/dev/vo_layer0 rw", args)
            background.start_gesture("benchmark", [[58, 448]], "只看菜单栏")
            args = call.call_args.args[0]
            self.assertNotIn("只看菜单栏", str(args))
            self.assertNotIn("PrivateNetwork=yes", args)
            self.assertIn("RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", args)
            self.assertEqual(len(list(background.UI.glob("inspect-*"))), 1)

    def test_no_voice_promotion(self):
        self.p.item["job"] = {"id": 1}
        self.assertRaises(ValueError, self.p.handle, "center:vision")

    def test_receipt(self):
        p = self.p
        background.save(
            background.UI / "gesture-status.json",
            dict(done=1, count=1, app="benchmark", status="示例", steps=["已发送", "仍未验证"]),
        )
        p.handle("屏幕操作")
        p.render()
        p.tap(540, 87)
        self.assertIn("仍未验证", p.item["body"])


if __name__ == "__main__":
    unittest.main()
