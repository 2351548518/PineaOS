"""640x480 navigation regression tests. Run with --preview to render synthetic screens."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel


def offline(path, **args):
    if path == "timeline":
        return dict(session=dict(id="1", name="日常对话"), key="yes", jobs=[], events=[])
    if path == "sessions":
        return dict(
            sessions=[
                dict(id="1", name="日常对话", active="1"),
                dict(id="2", name="桌面与本地模型", active="0"),
            ]
        )
    if path == "background":
        return dict(memory_kb=5320, jobs=[], recent=[])
    if path == "tasks":
        return dict(jobs=[])
    if path == "files":
        return dict(files=[])
    raise AssertionError((path, args))


class Navigation(unittest.TestCase):
    def setUp(self):
        self.p = Panel(offline)
        for name, result in [
            ("background.remaining", 0),
            ("operator_scope.catalog", {"benchmark": dict(name="跑分", sensor="无传感器")}),
        ]:
            mock = patch(name, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)
        self.p.render()

    def test_back_dismisses_only_the_topmost_surface(self):
        p = self.p
        p.swipe(114, 8)
        p.render()
        p.banner = "提示"
        self.assertIsNone(p.nav_back())
        self.assertEqual((p.banner, p.overlay), ("", "drawer"))
        self.assertIsNone(p.nav_back())
        self.assertEqual((p.page, p.overlay), ("首页", ""))
        self.assertEqual(p.nav_back(), "home-os")
        p.render()
        p.tap(57, 425)
        p.render()
        self.assertEqual(p.overlay, "attach")
        self.assertIsNone(p.nav_back())
        self.assertEqual(p.overlay, "")
        p.handle("quick-panel")
        with patch.object(p, "call", side_effect=OSError("offline")):
            p.render()
        self.assertEqual(p.overlay, "")
        self.assertEqual(p.tap(480, 291), "home-os")
        self.assertIsNone(p.tap(305, 425))

    def test_two_drawers_and_backdrop_block_underlying_actions(self):
        p = self.p
        p.tap(43, 42)
        p.render()
        # The right-hand backdrop covers the chat's exit, camera and keyboard.
        self.assertIsNone(p.tap(588, 42))
        p.render()
        p.swipe(-140, 9)
        p.render()
        self.assertEqual(p.overlay, "quick")
        self.assertIsNone(p.tap(57, 425))
        self.assertEqual(p.overlay, "")
        p.swipe(120, 5)
        p.render()
        p.tap(285, 32)
        p.render()
        self.assertEqual(p.overlay, "quick")
        p.swipe(130, 3)
        self.assertEqual(p.overlay, "")
        p.swipe(2, 110)
        self.assertGreater(p.offset, 0)

    def test_shortcuts_are_siblings_not_a_stack(self):
        p = self.p
        for x, y, expected in (
            (151, 225, "任务"),
            (385, 220, "文件"),
            (514, 228, "全局搜索"),
            (192, 282, "目标与计划"),
            (393, 285, "自动化"),
            (503, 285, "技能库"),
            (225, 369, "终端"),
            (355, 369, "SSH 主机"),
            (239, 102, "屏幕操作"),
            (469, 100, "后台中心"),
        ):
            with self.subTest(page=expected):
                p.render()
                p.tap(449, 42)
                p.render()
                self.assertEqual(p.overlay, "quick")
                p.tap(x, y)
                self.assertEqual((p.page, p.overlay), (expected, ""))
                self.assertIsNone(p.nav_back())
                self.assertEqual(p.page, "首页")

    def test_ai_is_default_and_manual_is_separate(self):
        p = self.p
        for source in ("drawer", "quick-panel", "home"):
            p.render()
            if source != "home":
                p.handle(source)
                p.render()
            p.tap(*{"drawer": (203, 446), "quick-panel": (206, 104), "home": (83, 329)}[source])
            p.render()
            self.assertEqual(p.page, "屏幕操作")
            keys = [key for _, key in p.actions]
            self.assertIn("center:auto-target:benchmark", keys)
            self.assertFalse(any(str(k).startswith("center:preset:") for k in keys))
            p.tap(315, 88)
            p.render()
            self.assertEqual(p.page, "固定手势")
            self.assertTrue(any(str(k).startswith("center:preset:") for _, k in p.actions))
            self.assertIsNone(p.nav_back())
            self.assertEqual(p.page, "屏幕操作")
            p.render()
            p.tap(589, 36)
            self.assertEqual(p.page, "首页")

    def test_background_tabs_allow_home_and_back(self):
        p = self.p
        p.tap(461, 313)
        p.render()
        self.assertEqual(p.page, "后台中心")
        p.handle("center:recent")
        p.render()
        self.assertEqual(p.tap(512, 31), "home-os")
        self.assertIsNone(p.nav_back())
        self.assertEqual(p.page, "首页")
        p.handle("功能")
        p.handle("后台中心")
        p.render()
        p.tap(583, 34)
        self.assertEqual(p.page, "功能")
        p.render()
        p.tap(430, 34)
        self.assertEqual(p.page, "首页")

    def test_editor_back_restores_chat_draft(self):
        p = self.p
        p.input_text = "未发送"
        p.handle("屏幕操作")
        p.lab_prompt("auto-goal", "跑分", "测试")
        p.render()
        self.assertEqual(p.tap(509, 30), "home-os")
        p.nav_back()
        self.assertEqual((p.page, p.input_text), ("屏幕操作", "未发送"))
        p.nav_back()
        self.assertEqual((p.page, p.input_text), ("首页", "未发送"))
        self.assertEqual(p.nav_back(), "home-os")

    def test_nested_terminal_and_pet_back(self):
        p = self.p
        p.swipe(-120, 3)
        p.render()
        p.tap(187, 376)
        p.render()
        p.tap(539, 437)
        self.assertEqual(p.item["mode"], "keyboard")
        p.nav_back()
        self.assertEqual((p.page, p.item["mode"]), ("终端", "console"))
        p.nav_back()
        self.assertEqual(p.page, "首页")
        p.handle("pet:open")
        p.handle("pet:settings")
        p.nav_back()
        self.assertEqual((p.page, p.pet.page_mode), ("宠物", "home"))
        p.nav_back()
        self.assertEqual(p.page, "首页")


if __name__ == "__main__":
    if "--preview" in sys.argv:
        with patch("background.remaining", return_value=0):
            p = Panel(offline)
            for screen in ("home", "drawer", "quick-panel", "后台中心"):
                if screen != "home":
                    p.handle(screen)
                path = (
                    ROOT
                    / "docs"
                    / ("flat-" + ("background" if screen == "后台中心" else screen) + ".png")
                )
                p.render().save(path)
    else:
        unittest.main()
