"""Pure desktop tests, using synthetic icon files and clock values, never the device."""

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from desktop_ui import Desktop


def app(key="camera", name="相机", icon="", managed=False):
    return {"id": key, "name": name, "icon": icon, "managed": managed}


class SurfaceTest(unittest.TestCase):
    def setUp(self):
        self.desktop = Desktop()
        self.desktop.clock = lambda: datetime(2026, 12, 19, 13, 9)
        self.apps = [
            app(),
            app("photos", "相册"),
            app("benchmark", "跑分", managed=True),
            app("minicpm_go", "MiniCPM Go", managed=True),
        ] + [app("tool_" + str(n), "应用 " + str(n)) for n in range(13)]

    def check(self, pic):
        self.assertEqual(pic.size, (640, 480))
        self.assertEqual(pic.mode, "RGB")
        self.assertEqual(len(pic.tobytes()), 640 * 480 * 3)

    def test_priority_and_pagination(self):
        ui = self.desktop
        order = [row["id"] for row in self.apps]
        self.check(ui.draw(self.apps))
        self.assertEqual(ui.pages, 3)
        self.assertEqual(ui.tap(90, 190), "minicpm_go")
        self.assertEqual(ui.tap(240, 190), "benchmark")
        self.assertEqual(ui.tap(392, 190), "camera")
        self.assertEqual(ui.tap(547, 190), "photos")
        self.assertEqual(ui.tap(164, 432), "@ai")
        self.assertEqual(ui.tap(447, 416), "@jobs")
        self.assertEqual(ui.tap(556, 442), "@next")
        self.assertIsNone(ui.tap(68, 441))
        self.assertIsNone(ui.tap(163, 216))  # gap
        self.assertEqual([row["id"] for row in self.apps], order)
        for page in (1, 2):
            self.check(ui.draw(self.apps, page))
            self.assertEqual(ui.tap(72, 441), "@prev")
        self.assertEqual(ui.tap(90, 190), "tool_12")
        self.assertIsNone(ui.tap(240, 190))
        self.assertIsNone(ui.tap(541, 440))
        ui.draw(self.apps, 100)
        self.assertEqual(ui.page, 2)
        ui.draw(self.apps, -2)
        self.assertEqual(ui.page, 0)
        self.assertIsNone(ui.tap(640, 480))

    def test_drag_target_lookup_never_activates_settings(self):
        ui = self.desktop
        ui.draw(self.apps)
        hits = ui._hits.copy()
        self.assertEqual(ui.target_at(586, 54), ":settings")
        self.assertFalse(ui.settings)
        self.assertEqual(ui._hits, hits)
        self.assertEqual(ui.target_at(240, 190), "benchmark")
        ui.tap(586, 54)
        ui.draw(self.apps)
        hits = ui._hits.copy()
        self.assertEqual(ui.target_at(563, 309), ":theme:3")
        self.assertIsNone(ui.theme)
        self.assertEqual(ui.target_at(160, 420), "@refresh")
        self.assertTrue(ui.settings)
        self.assertEqual(ui._hits, hits)

    def test_settings_and_cancel(self):
        ui = self.desktop
        ui.draw(self.apps)
        self.assertIsNone(ui.tap(586, 54))
        self.assertTrue(ui.settings)
        self.assertIsNone(ui.tap(90, 190))  # old app rectangles cannot leak into settings
        self.check(ui.draw(self.apps))
        self.assertIsNone(ui.tap(90, 190))
        ui.tap(563, 309)
        self.assertEqual(ui.theme, 3)
        ui.tap(48, 44)
        self.assertFalse(ui.settings)
        night = ui.draw(self.apps)
        ui.tap(586, 54)
        ui.draw(self.apps)
        ui.tap(64, 309)
        self.assertIsNone(ui.theme)
        self.assertEqual(ui.tap(478, 420), "@jobs")
        self.assertFalse(ui.settings)
        self.assertNotEqual(ui.draw(self.apps).getpixel((2, 2)), night.getpixel((2, 2)))
        ui.tap(586, 54)
        ui.draw(self.apps)
        self.assertEqual(ui.tap(160, 420), "@refresh")
        self.assertFalse(ui.settings)

    def test_transition_clears_underlying_targets(self):
        ui = self.desktop
        for kind in ("loading", "error", "returning"):
            ui.draw(self.apps)
            self.check(ui.transition(app("bad", "很长的名字" * 80), kind, "异常\n" * 500))
            self.assertEqual(ui._hits, [])
            self.assertIsNone(ui.tap(90, 190))
            self.assertIsNone(ui.tap(478, 420))

    def test_loading_copy_has_no_confirmation_actions(self):
        ui = self.desktop
        import desktop_ui

        def lines(detail="", **options):
            with patch("desktop_ui._center", wraps=desktop_ui._center) as render:
                self.check(ui.transition(dict(self.apps[0], **options), "loading", detail))
                self.assertEqual(ui._hits, [])
                return [item.args[3] for item in render.call_args_list]

        risk = "启动后会使用麦克风。"
        for copy in (lines(risk), lines(notice=risk), lines(compat=True, notice=risk)):
            self.assertIn(risk, copy)
            self.assertNotIn("确认打开", copy)
            self.assertNotIn("取消", copy)
        self.assertIn("兼容打开", "".join(lines(compat=True)))
        self.assertIn("底部上滑回桌面", "".join(lines(managed=True)))

    def test_no_stock_or_route_controls(self):
        ui = self.desktop
        ui.draw(self.apps)
        self.assertNotIn("@stock", dict(ui._hits).values())
        ui.tap(585, 48)
        ui.draw(self.apps)
        self.assertNotIn("@stock", dict(ui._hits).values())
        self.assertEqual(ui.tap(420, 51), "@warm")
        self.assertTrue(ui.settings)
        self.assertEqual(ui.tap(460, 401), "@jobs")
        self.assertFalse(ui.settings)

    def test_icons_invalid_and_refresh(self):
        ui = self.desktop
        with tempfile.TemporaryDirectory() as root:
            icon = Path(root) / "彩色图标.png"
            icon.write_bytes(b"not-a-png")
            mixed = [
                app("tiny", "相机", str(icon)),
                app("bad", "", str(Path(root) / "none.png")),
                app("sound", "中英 mixed name 超长" * 20, str(Path(root) / "voice.json")),
                app("map_ocr_cam2", "文字识别", str(icon.parent)),
            ]
            self.check(ui.draw(mixed))
            Image.new("RGBA", (12, 12), (31, 137, 7, 255)).save(icon)
            ui.tap(586, 54)
            ui.draw(mixed)
            self.assertEqual(ui.tap(160, 420), "@refresh")
            self.assertEqual(ui.draw(mixed).getpixel((87, 168)), (31, 137, 7))
            self.assertEqual(ui.tap(88, 195), "tiny")
            self.assertEqual(ui.tap(241, 195), "bad")
            self.assertEqual(ui.tap(395, 195), "sound")

    def test_empty_and_reserved_commands(self):
        ui = self.desktop
        self.check(ui.draw([app("@stock"), app(":theme:3"), app("")]))
        self.assertEqual(ui.pages, 1)
        self.assertIsNone(ui.tap(90, 190))
        self.assertEqual(ui.tap(320, 325), "@refresh")
        self.check(ui.draw([]))
        self.assertIsNone(ui.tap(66, 440))
        self.assertIsNone(ui.tap(586, 440))

    def test_clock_and_fallbacks(self):
        ui = self.desktop
        keys = (
            "benchmark",
            "camera",
            "settings",
            "photo",
            "scan_qrcode",
            "face",
            "detect",
            "file",
            "clock",
            "terminal",
            "video",
            "ocr",
            "imu",
            "network",
            "wifi",
            "vision",
            "voice",
            "launcher",
        )
        items = [app(key, key, "/missing/assets/" + key + ".json") for key in keys]
        colors = set()
        for h in (6, 12, 17, 23):
            ui.clock = lambda: datetime(2026, 12, 19, h, 9)
            colors.add(ui.draw(items).getpixel((4, 4)))
        self.assertEqual(len(colors), 4)
        for p in range(ui.pages):
            self.check(ui.draw(items, p))
        self.assertEqual(ui.tap(90, 190), "voice")


if __name__ == "__main__":
    unittest.main()
