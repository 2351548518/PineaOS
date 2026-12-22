"""Synthetic in-memory tests only. Never capture or store a user frame."""

from pathlib import Path
import sys
import unittest
import weakref
import gc
from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from motion import opening, waiting, returning, paging


class TestMotion(unittest.TestCase):
    def setUp(self):
        self.home = Image.new("RGB", (640, 480), "#D2E0EE")
        self.loading = Image.new("RGB", (640, 480), "#EFEFEF")
        draw = ImageDraw.Draw(self.loading)
        draw.rounded_rectangle((20, 69, 620, 348), radius=27, fill="white")
        draw.rectangle((282, 88, 357, 163), fill="#07AB5F")
        self.last = Image.new("RGB", (640, 480), "#1C3540")
        self.other = Image.new("RGB", (640, 480), "#D75361")

    def test_anchors(self):
        for fn, a, b, pos in (
            (opening, self.home, self.loading, (87, 168)),
            (returning, self.last, self.home, None),
            (paging, self.home, self.other, 1),
        ):
            for t, src in ((0, a), (-0.01, a), (1, b), (1.1, b)):
                pic = fn(a, b, pos, t)
                self.assertIsNot(pic, src)
                self.assertEqual(pic.tobytes(), src.tobytes())

    def test_opening_icon_and_collapse(self):
        pic = opening(self.home, self.loading, (87, 168), 0.3)
        self.assertNotEqual(pic.getpixel((242, 160)), self.home.getpixel((242, 160)))
        self.assertEqual(pic.getpixel((242, 160)), (7, 171, 95))
        shrink = returning(self.last, self.home, (87, 168), 0.45)
        self.assertEqual(shrink.getpixel((630, 470)), self.home.getpixel((630, 470)))
        self.assertNotEqual(shrink.getpixel((91, 166)), self.home.getpixel((91, 166)))

    def test_paging_sign_and_stationary_chrome(self):
        for direction, colors in ((1, [self.home, self.other]), (-1, [self.other, self.home])):
            mid = paging(self.home, self.other, direction, 0.5)
            self.assertEqual(mid.getpixel((176, 246)), colors[0].getpixel((176, 246)))
            self.assertEqual(mid.getpixel((464, 246)), colors[1].getpixel((464, 246)))
        for x in (0, 320, 639):
            self.assertEqual(
                paging(self.home, self.other, 1, 0.2).getpixel((x, 50)), self.home.getpixel((x, 50))
            )

    def test_wait_loop_changes_only_dots(self):
        start = waiting(self.loading, 0)
        self.assertEqual(start.tobytes(), self.loading.tobytes())
        self.assertIsNot(start, self.loading)
        a = waiting(self.loading, 0.4)
        b = waiting(self.loading, 0.8)
        box = ImageChops.difference(a, b).getbbox()
        self.assertIsNotNone(box)
        l, t, r, bottom = box
        self.assertTrue(278 <= l < r <= 362 and 389 <= t < bottom <= 429)

    def test_no_mutation_even_at_edges(self):
        original = [s.tobytes() for s in (self.home, self.loading, self.last)]
        for center in (None, (0, 0), (639, 479), (-12, 1000), (552, 305)):
            for p in (0.09, 0.48, 0.6, 0.88, 0.999):
                for frame in (
                    opening(self.home, self.loading, center, p),
                    returning(self.last, self.home, center, p),
                ):
                    self.assertEqual(frame.mode, "RGB")
                    self.assertEqual(frame.size, (640, 480))
        self.assertEqual(original, [s.tobytes() for s in (self.home, self.loading, self.last)])

    def test_frames_are_not_kept(self):
        sample = self.last.copy()
        ref = weakref.ref(sample)
        frame = returning(sample, self.home, (87, 168), 0.33)
        del sample
        gc.collect()
        self.assertIsNone(ref())
        self.assertEqual(frame.size, (640, 480))


if __name__ == "__main__":
    unittest.main()
