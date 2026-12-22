"""Synthetic camera pixels only. Exercise both desktop scanout paths."""

from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui as ui

SAMPLE = random.Random(34).randbytes(192 * 144 * 3)
OTHER = random.Random(35).randbytes(192 * 144 * 3)
STATS = dict(mood="开心", bond="玩伴", count=32, days=5, level=3, habit="午后击掌", quiet=False)


def surface(sheet="live", audio="listening", seconds=300, rgb=SAMPLE, packed=False, skin=4):
    return ui.detail(
        skin,
        sheet,
        "测试提示",
        audio,
        STATS,
        False,
        "来猜猜看！",
        rgb,
        remaining=seconds,
        packed=packed,
    )


class VideoSurface(unittest.TestCase):
    def setUp(self):
        ui._call_surface.cache_clear()
        self.addCleanup(ui._call_surface.cache_clear)

    def test_separate_approval_interrupt_and_end_hitboxes(self):
        for page, action in (("talk", "approve"), ("live", "interrupt")):
            for x, y in ((24, 380), (114, 420), (212, 450)):
                self.assertEqual(ui.sheet_hit(x, y, page), "back")
            for x, y in ((225, 380), (418, 415), (615, 450)):
                self.assertEqual(ui.sheet_hit(x, y, page), action)
            for x, y in (
                (23, 380),
                (213, 400),
                (224, 416),
                (616, 449),
                (470, 451),
                (300, 379),
                (110, 150),
                (290, 310),
                (610, 10),
            ):
                self.assertIsNone(ui.sheet_hit(x, y, page))
        for page in set(ui._DETAILS) - {"live"}:
            self.assertNotEqual(ui.sheet_hit(418, 415, page), "interrupt")

    def test_clear_duration_and_opt_in_prompts_fit(self):
        original = ui._text
        seen = []

        def checked(draw, x, y, msg, size, color, width, **kwargs):
            self.assertLessEqual(ui._font(size).getlength(msg), width, msg)
            seen.append(msg)
            return original(draw, x, y, msg, size, color, width, **kwargs)

        with patch.object(ui, "_text", checked):
            surface("talk")
            copy = "".join(seen)
            for word in (
                "本机预览",
                "开麦",
                "仅授权这一次",
                "积分",
                "持续上传麦克风音频",
                "每秒上传 1 张画面",
                "确认后连接云端",
                "关麦",
                "恢复本地识别",
            ):
                self.assertIn(word, copy)
            seen.clear()
            for skin in range(6):
                surface(audio="speaking", skin=skin)
            copy = "".join(seen)
            for word in (
                "全双工",
                "随时开口打断",
                "持续上传麦克风音频",
                "每秒上传 1 张画面",
                "关麦",
                "恢复本地识别",
                *ui._NAMES,
            ):
                self.assertIn(word, copy)

    def test_switching_camera_frames_does_not_redraw_or_retain_pixels(self):
        first = surface()
        next_frame = surface(rgb=OTHER)
        self.assertEqual(ui._call_surface.cache_info().misses, 1)
        self.assertEqual(ui._call_surface.cache_info().hits, 1)
        left, top, right, bottom = ImageChops.difference(first, next_frame).getbbox()
        self.assertEqual((left, top, right, bottom), (35, 91, 227, 235))
        template = ui._call_surface(4, True, "listening", True, False)
        self.assertNotIn(SAMPLE[24000:24256], template.surface.tobytes())
        self.assertNotIn(OTHER[24000:24256], template.surface.tobytes())
        first.paste("red", (0, 0, 640, 480))
        self.assertNotEqual(first.tobytes(), surface().tobytes())
        self.assertTrue(surface(rgb=OTHER).tobytes() == next_frame.tobytes())
        surface("note", rgb=None)
        self.assertEqual(ui._call_surface.cache_info().currsize, 0)

    def test_missing_preview_never_reuses_a_live_frame(self):
        for sheet in ("live", "talk"):
            blank = surface(sheet, rgb=None).tobytes()
            for rgb in (None, False, b"", SAMPLE + b"1", SAMPLE[:-1], bytearray(SAMPLE)):
                self.assertNotEqual(surface(sheet, packed=True), blank)
                self.assertTrue(surface(sheet, rgb=rgb, packed=True) == blank)

    def test_countdown_only_redraws_clock_and_tracks_audio_state(self):
        with patch.object(ui, "_timer", wraps=ui._timer) as timer:
            original = surface(seconds=300)
            surface(seconds=300, rgb=OTHER)
            self.assertEqual(timer.call_count, 1)
            short = surface(seconds=7)
            self.assertEqual(timer.call_count, 2)
            box = ImageChops.difference(original, short).getbbox()
            self.assertIsNotNone(box)
            self.assertTrue(box[0] >= 453 and box[1] >= 16 and box[2] <= 617 and box[3] <= 65)
            self.assertTrue(original.tobytes() == surface(seconds=999).tobytes())
            self.assertTrue(surface(seconds=-5).tobytes() == surface(seconds=0).tobytes())
        states = ("preparing", "connecting", "listening", "speaking", "interrupted")
        self.assertEqual(
            len({surface(audio=s).crop((236, 90, 612, 148)).tobytes() for s in states}), 5
        )
        self.assertTrue(
            surface(audio="unexpected").tobytes() == surface(audio="preparing").tobytes()
        )

    def test_packed_output_matches_pillow_for_native_and_fallback_paths(self):
        # Reproduce the native API at the Python boundary to inspect the exact
        # immutable background it sees. test_native29 checks the C kernel.
        def native(base, tile, mask):
            self.assertIs(type(base), bytes)
            self.assertEqual(len(base), 640 * 480 * 3)
            self.assertNotIn(SAMPLE[24000:24256], base)
            self.assertNotIn(OTHER[24000:24256], base)
            out = Image.frombytes("RGB", (640, 480), base)
            out.paste(
                Image.frombytes("RGB", (192, 144), tile),
                (35, 91),
                Image.frombytes("L", (192, 144), mask),
            )
            return out.tobytes()

        for sheet, rgb in (("talk", SAMPLE), ("live", SAMPLE), ("live", None)):
            ticks = (300, 299, 60, 59, 15, 9, 1, 0, 300)
            reference = [surface(sheet, seconds=s, rgb=rgb).tobytes() for s in ticks]
            for kernel in (None, native):
                with patch.object(ui, "_panel29", kernel):
                    ui._call_surface.cache_clear()
                    for s, expected in zip(ticks, reference):
                        self.assertTrue(
                            surface(sheet, seconds=s, rgb=rgb, packed=True) == expected,
                            (sheet, s, kernel),
                        )
                    self.assertEqual(ui._call_surface.cache_info().misses, 1)
                    if rgb is not None:
                        self.assertNotEqual(surface(sheet, rgb=OTHER, packed=True), reference[-1])

    def test_other_detail_pages_remain_compatible(self):
        for page in set(ui._DETAILS) - {"live", "talk"}:
            old = ui.detail(4, page, "测试提示", "listening", STATS, False, "来猜猜看！", SAMPLE)
            self.assertTrue(old.tobytes() == surface(page, packed=True), page)


if __name__ == "__main__":
    unittest.main()
