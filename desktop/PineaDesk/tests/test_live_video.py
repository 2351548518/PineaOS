"""Five minute real-time panel. All camera tiles are deterministic noise."""

from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui as ui

SAMPLE = random.Random(35).randbytes(192 * 144 * 3)
PARTNER = (237, 91, 377, 235)


def page(
    skin=4,
    pose="wave",
    frame=3,
    sheet="live",
    state="listening",
    seconds=300,
    tile=SAMPLE,
    packed=False,
):
    return ui.detail(
        skin,
        sheet,
        "",
        state,
        {},
        False,
        "",
        tile,
        remaining=seconds,
        pose=pose,
        frame=frame,
        packed=packed,
    )


class PartnerPanel(unittest.TestCase):
    def setUp(self):
        ui._clear_call()
        self.addCleanup(ui._clear_call)

    def test_countdown_minutes_warning_and_limit(self):
        labels = []

        def capture(d, x, y, label, size, color, width, **kwargs):
            self.assertLessEqual(ui._font(size).getlength(label), width)
            if y == 40:
                labels.append((label, color))

        with patch.object(ui, "_center", capture):
            page(sheet="talk", seconds=5)
            for t in (400, 299, 60, 59, 11, 10, 1, -1):
                page(seconds=t)
        self.assertEqual(
            labels,
            [
                ("最长 05:00", ui.TEAL),
                ("剩余 05:00", ui.TEAL),
                ("剩余 04:59", ui.TEAL),
                ("剩余 01:00", ui.TEAL),
                ("剩余 00:59", ui.TEAL),
                ("剩余 00:11", ui.TEAL),
                ("剩余 00:10", ui._RED),
                ("剩余 00:01", ui._RED),
                ("剩余 00:00", ui._RED),
            ],
        )

    def test_call_and_opt_in_animate_only_the_center_tile(self):
        for sheet in ("talk", "live"):
            for skin in range(6):
                a = page(skin, "talk", 0, sheet)
                b = page(skin, "talk", 2, sheet)
                bounds = ImageChops.difference(a, b).getbbox()
                self.assertIsNotNone(bounds, (sheet, skin))
                x, y, right, bottom = bounds
                self.assertTrue(x >= 237 and y >= 91 and right <= 377 and bottom <= 235)
                self.assertEqual(b.crop(PARTNER).tobytes(), ui._partner_tile(skin, "talk", 2))
                self.assertTrue(b.tobytes() == page(skin, "talk", 10, sheet).tobytes())

    def test_close_open_mouth_and_distinct_actions_for_pixel_pets(self):
        for skin in range(3):

            def mouth(f):
                colors = ui._pet(skin, "talk", f, True).crop((38, 44, 48, 56)).getcolors()
                return {rgb for _, rgb in colors}

            dark = (139, 54, 81, 255)
            self.assertNotIn(dark, mouth(0))
            self.assertIn(dark, mouth(2))
            self.assertNotIn(dark, mouth(7))
            actions = ("idle", "talk", "play", "eat", "nap", "wave", "heart")
            self.assertEqual(len({ui._partner_tile(skin, p, 3) for p in actions}), len(actions))

    def test_no_cross_frame_pixels_or_reconstructed_static_chrome(self):
        def compositor(base, preview, mask, pet):
            self.assertEqual(len(base), 640 * 480 * 3)
            self.assertEqual(len(mask), 192 * 144)
            self.assertEqual(len(pet), 140 * 144 * 3)
            self.assertNotIn(SAMPLE[25000:25400], base)
            self.assertNotIn(SAMPLE[25000:25400], pet)
            pic = Image.frombytes("RGB", (640, 480), base)
            if preview:
                pic.paste(
                    Image.frombytes("RGB", (192, 144), preview),
                    (35, 91),
                    Image.frombytes("L", (192, 144), mask),
                )
            pic.paste(Image.frombytes("RGB", (140, 144), pet), (237, 91))
            return pic.tobytes()

        for rgb in (None, SAMPLE):
            sequence = ((0, 300), (2, 300), (3, 299), (4, 11), (5, 10), (6, 8), (7, 0))
            ref = [page(2, "talk", f, seconds=sec, tile=rgb).tobytes() for f, sec in sequence]
            with (
                patch.object(ui, "_panel35", compositor),
                patch.object(ui, "_panel29", side_effect=AssertionError),
            ):
                ui._clear_call()
                for (f, sec), expected in zip(sequence, ref):
                    got = page(2, "talk", f, seconds=sec, tile=rgb, packed=True)
                    self.assertTrue(got == expected, (f, sec))
                self.assertEqual(ui._call_surface.cache_info().misses, 1)

    def test_cache_limit_and_release_after_leaving_call(self):
        for skin in range(6):
            for pose in ("talk", "nap", "eat", "play"):
                for f in range(8):
                    raw = ui._partner_tile(skin, pose, f)
                    self.assertEqual(len(raw), 140 * 144 * 3)
        self.assertEqual(ui._partner_tile.cache_info().currsize, 8)
        misses = ui._partner_tile.cache_info().misses
        for _ in range(100):
            for f in range(8):
                ui._partner_tile(5, "play", f)
        self.assertEqual(ui._partner_tile.cache_info().misses, misses)
        ui.detail(4, "note", "本地测试", "", {}, False, "", None)
        self.assertEqual(ui._partner_tile.cache_info().currsize, 0)
        self.assertEqual(ui._call_surface.cache_info().currsize, 0)


if __name__ == "__main__":
    unittest.main()
