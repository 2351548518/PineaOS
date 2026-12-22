"""Synthetic surfaces; no board, camera, shared settings or network access."""

from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import buddy_ui as buddy
from desktop_ui import Desktop


class DesktopCompanionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.desktop = Desktop()
        cls.desktop.clock = lambda: datetime(2026, 12, 23, 23, 59)
        cls.apps = [dict(id="demo" + str(i), name="测试", managed=True, icon="") for i in range(10)]
        cls.base = cls.desktop.draw(cls.apps)

    def draw(self, **opts):
        data = dict(
            status="on",
            cloud=True,
            opened=False,
            message="",
            source="local",
            pose="idle",
            frame=0,
            skin=0,
            quota=5,
        )
        data.update(opts)
        return buddy.render(self.base, **data)

    def test_touch_regions_and_original_hits(self):
        self.assertEqual(buddy.hit(282, 62, False), "hello")
        self.assertEqual(buddy.hit(410, 64, False), "open")
        self.assertEqual(buddy.hit(329, 60, False), "hello")
        self.assertEqual(buddy.hit(330, 60, False), "open")
        for x, y in ((20, 30), (545, 60), (330, 118), (23, 133), (124, 278), (620, 119)):
            self.assertIsNone(buddy.hit(x, y, False))
        for (left, top, right, bottom), _ in self.desktop._hits:
            for x in range(left, right):
                self.assertIsNone(buddy.hit(x, top, False))
                self.assertIsNone(buddy.hit(x, bottom - 1, False))

    def test_modal_buttons_exclude_spacers(self):
        for x, y, action in (
            (126, 404, "local"),
            (322, 404, "cloud"),
            (515, 404, "off"),
            (562, 68, "close"),
        ):
            self.assertEqual(buddy.hit(x, y, True), action)
        for x, y in ((218, 414), (420, 414), (280, 65), (344, 129), (223, 287), (600, 461)):
            self.assertIsNone(buddy.hit(x, y, True))

    def test_sensor_indicator_is_independent_of_speech(self):
        idle = self.draw(message="")
        talk = self.draw(message="把小爪子也举高高！", source="cloud", pose="joy")
        long = self.draw(message="我也来啦，伸出小爪子，和你隔空击个掌吧！")
        rect = (338, 31, 365, 55)
        pixels = idle.crop(rect).tobytes()
        for frame in (talk, long):
            self.assertEqual(pixels, frame.crop(rect).tobytes())
        self.assertNotEqual(pixels, self.draw(status="off").crop(rect).tobytes())
        # The cloud-enabled marker is distinct even when a local reply is shown.
        self.assertNotEqual(
            self.draw(cloud=False, message="早安").crop((338, 62, 365, 84)).tobytes(),
            self.draw(cloud=True, message="早安").crop((338, 62, 365, 84)).tobytes(),
        )
        # Framing guidance is always generated locally, even over a previous MAP bubble.
        self.assertEqual(
            self.draw(hand="partial", message="早安", source="cloud").tobytes(),
            self.draw(hand="partial", message="").tobytes(),
        )

    def test_clipping_and_base_integrity(self):
        original = self.base.tobytes()
        for state in ("off", "starting", "on", "busy", "warm", "low", "error"):
            pic = self.draw(status=state, message=("\n松果\x00" * 160), frame=859, skin=98)
            self.assertEqual((pic.mode, pic.size), ("RGB", (640, 480)))
            self.assertIsNot(pic, self.base)
            left, top, right, bottom = ImageChops.difference(self.base, pic).getbbox()
            self.assertTrue(240 <= left < right <= 545)
            self.assertTrue(6 <= top < bottom <= 118)
        self.assertEqual(original, self.base.tobytes())

    def test_quota_updates_and_selection(self):
        base = self.draw(opened=True)
        self.assertNotEqual(base.tobytes(), self.draw(opened=True, quota=0).tobytes())
        self.assertNotEqual(base.tobytes(), self.draw(opened=True, cloud=False).tobytes())
        self.assertNotEqual(base.tobytes(), self.draw(opened=True, status="off").tobytes())
        self.assertEqual(
            self.draw(opened=True, quota=120).tobytes(), self.draw(opened=True, quota=200).tobytes()
        )

    def test_touch_reactions_do_not_depend_on_camera(self):
        for status in ("off", "starting", "busy", "warm", "low", "error"):
            for skin in range(6):
                with self.subTest(status=status, skin=skin):
                    idle = self.draw(status=status, skin=skin)
                    buddy._bubble.cache_clear()
                    with patch.object(buddy, "_text", wraps=buddy._text) as draw:
                        pat = self.draw(
                            status=status, skin=skin, pose="hug", frame=4, message="给你一个抱抱！"
                        )
                    self.assertEqual(draw.call_args_list[0].args[3], "给你一个抱抱！")
                    self.assertEqual(len(draw.call_args_list), 2)
                    pet = (240, 6, 325, 116)
                    self.assertNotEqual(idle.crop(pet).tobytes(), pat.crop(pet).tobytes())
                    self.assertNotEqual(
                        idle.crop((370, 30, 529, 84)).tobytes(),
                        pat.crop((370, 30, 529, 84)).tobytes(),
                    )

    def test_offline_always_hides_cloud_quota_and_keeps_touch_guidance(self):
        buddy._panel_surface.cache_clear()
        with patch.object(buddy, "_text", wraps=buddy._text) as draw:
            panel = self.draw(opened=True, status="off", cloud=True, quota=6)
        copy = [entry.args[3] for entry in draw.call_args_list]
        self.assertIn("离线互动", copy)
        self.assertTrue(any("轻点宠物" in s for s in copy))
        self.assertTrue(any("长按宠物" in s for s in copy))
        self.assertEqual(
            panel.tobytes(), self.draw(opened=True, status="off", cloud=False, quota=0).tobytes()
        )
        self.assertEqual(
            self.draw(opened=True, cloud=False, quota=0).tobytes(),
            self.draw(opened=True, cloud=False, quota=6).tobytes(),
        )
        self.assertNotEqual(
            self.draw(opened=True, cloud=True, quota=0).tobytes(),
            self.draw(opened=True, cloud=True, quota=6).tobytes(),
        )

    def test_mode_labels_and_instructions_fit(self):
        self.assertEqual(
            [buddy._MODES[a][0] for _, a in buddy._CHOICES], ["本地识别", "云端陪伴", "离线互动"]
        )
        for status in buddy._STATES:
            for cloud in (False, True):
                buddy._panel_surface.cache_clear()
                with (
                    patch.object(buddy, "_text", wraps=buddy._text) as left,
                    patch.object(buddy, "_center", wraps=buddy._center) as centered,
                ):
                    self.draw(opened=True, status=status, cloud=cloud)
                for entry in left.call_args_list + centered.call_args_list:
                    msg, size = entry.args[3:5]
                    width = entry.args[6] if len(entry.args) > 6 else 86  # Return button
                    self.assertLessEqual(buddy._font(size).getlength(msg), width, msg)

    def test_camera_pixels_only_in_active_open_panel(self):
        rgb = bytes([221, 124, 17]) * (192 * 144)
        original = self.base.tobytes()
        for state in ("off", "starting", "error", "busy", "low", "warm"):
            self.assertEqual(
                self.draw(opened=True, status=state).tobytes(),
                self.draw(opened=True, status=state, preview=rgb).tobytes(),
            )
        self.assertEqual(self.draw().tobytes(), self.draw(preview=rgb).tobytes())
        blank = self.draw(opened=True)
        self.assertEqual(blank.tobytes(), self.draw(opened=True, preview=rgb[:-1]).tobytes())
        first = self.draw(opened=True, preview=rgb)
        self.assertEqual(first.getpixel((110, 135)), (221, 124, 17))
        other = self.draw(opened=True, preview=bytes(len(rgb)))
        self.assertEqual(ImageChops.difference(first, other).getbbox(), (35, 91, 227, 235))
        self.assertEqual(self.draw(opened=True).tobytes(), blank.tobytes())
        self.assertEqual(original, self.base.tobytes())
        self.draw(opened=False)
        self.assertEqual(buddy._panel_surface.cache_info().currsize, 0)

    def test_hand_guidance_shown_on_both_surfaces(self):
        for mode in (False, True):
            labels = ["", "partial", "hand", *buddy._HANDS]
            rect = (249, 96, 606, 236) if mode else (331, 49, 530, 106)
            values = {self.draw(opened=mode, hand=h).crop(rect).tobytes() for h in labels}
            self.assertEqual(len(values), len(labels))
            self.assertEqual(
                self.draw(opened=mode, hand="unknown").tobytes(), self.draw(opened=mode).tobytes()
            )
            self.assertEqual(
                self.draw(opened=mode, status="off", hand="thumb").tobytes(),
                self.draw(opened=mode, status="off").tobytes(),
            )

    def test_consecutive_wave_label_on_both_surfaces(self):
        for opened in (False, True):

            def draw(n, hand="wave"):
                return self.draw(
                    hand=hand, opened=opened, waves=n, message="小爪子也挥起来啦！"
                ).tobytes()

            self.assertEqual(draw(0), draw(1))
            self.assertNotEqual(draw(1), draw(2))
            self.assertNotEqual(draw(2), draw(3))
            self.assertEqual(draw(99), draw(200))
            self.assertEqual(draw(99, "palm"), draw(0, "palm"))
        self.assertLessEqual(
            buddy._font(15).getlength(buddy._recognized("wave", 99)), buddy._BODY_WIDTH
        )

    def test_animates_with_bounded_tile_caches(self):
        buddy._bubble.cache_clear()
        buddy._pet.cache_clear()
        for skin in range(3):
            a = self.draw(skin=skin, pose="joy", frame=0)
            b = self.draw(skin=skin, pose="joy", frame=3)
            self.assertNotEqual(a.tobytes(), b.tobytes())
            for i in range(8):
                self.draw(skin=skin, pose="idle", frame=i)
        self.assertEqual(buddy._bubble.cache_info().misses, 1)
        self.assertLessEqual(buddy._pet.cache_info().currsize, 12)
        self.assertLessEqual(buddy._bubble.cache_info().currsize, 1)

    def test_message_wrapping(self):
        for msg in ("早安", "隔空击掌，我也伸出小爪子！", "棒" * 20):
            lines = buddy._lines(msg)
            self.assertEqual("".join(lines), msg)
            self.assertLessEqual(len(lines), 2)
            self.assertTrue(
                all(buddy._font(buddy._BODY_SIZE).getlength(s) <= buddy._BODY_WIDTH for s in lines)
            )

    def test_header_only_equals_full_frame_in_all_themes(self):
        ui = Desktop()
        ui.clock = self.desktop.clock
        for theme in range(4):
            ui.theme = theme
            page = ui.draw(self.apps)
            band = page.crop((0, 0, 640, 122))
            for skin in range(3):
                opts = dict(
                    status="on",
                    cloud=True,
                    opened=False,
                    message="隔空击个掌吧！",
                    source="local",
                    pose="joy",
                    frame=3,
                    skin=skin,
                    quota=6,
                )
                full = buddy.render(page, **opts)
                crop = buddy.render(band, **opts)
                self.assertEqual(full.crop((0, 0, 640, 122)).tobytes(), crop.tobytes())
                self.assertEqual(band.tobytes(), page.crop((0, 0, 640, 122)).tobytes())
                for rect in [(0, 0, 240, 122), (545, 0, 640, 122), (0, 118, 640, 480)]:
                    self.assertEqual(full.crop(rect).tobytes(), page.crop(rect).tobytes())
                self.assertEqual(buddy._pet(skin, "joy", 3).size, (95, 110))

    def test_no_third_text_row_even_with_indicators_and_long_messages(self):
        for status in buddy._STATES:
            for msg in ("", "你好", "我也来啦，伸出小爪子，和你隔空击个掌吧！", "长句" * 30):
                buddy._bubble.cache_clear()
                with patch.object(buddy, "_text", wraps=buddy._text) as draw:
                    self.draw(status=status, message=msg)
                self.assertEqual([entry.args[2] for entry in draw.call_args_list], [25, 55])
                if status == "on" and len(msg) > 20:
                    self.assertTrue(draw.call_args_list[1].args[3].endswith("…"))

    def test_long_sentences_and_wave_count(self):
        for msg in (
            "我也来啦，伸出小爪子，和你隔空击个掌吧！",
            "Hello! 左手挥挥，右手也挥挥！",
            "字" * 64,
        ):
            a, b = buddy._lines(msg)
            self.assertNotIn(b[0], "，。！？、；：,.!?;: ")
            self.assertTrue(
                all(buddy._font(buddy._BODY_SIZE).getlength(s) <= buddy._BODY_WIDTH for s in (a, b))
            )
        self.assertTrue(buddy._lines("字" * 64)[-1].endswith("…"))
        msg = "伸出小爪子和你一起挥手，挥个不停！"
        self.assertNotEqual(
            self.draw(message=msg, hand="wave", waves=2).tobytes(),
            self.draw(message=msg, hand="wave", waves=3).tobytes(),
        )


if __name__ == "__main__":
    unittest.main()
