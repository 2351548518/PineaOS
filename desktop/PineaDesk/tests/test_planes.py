"""Pixel invariants and navigation for version 0.15. No device interaction."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest, sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
from PIL import Image, ImageChops
import main, motion, desktop_ui as ui, overview, overlay, native_blit


class Planes(unittest.TestCase):
    def setUp(self):
        self.ui = ui.Desktop()
        self.ui.clock = lambda: datetime(2026, 12, 19, 13, 12)
        self.apps = [
            dict(
                id="minicpm_go" if not i else f"tool{i}",
                name="图标" + str(i),
                icon="",
                managed=True,
            )
            for i in range(11)
        ]

    def check(self, a, b, direction):
        aa, bb, sky = motion.planes(a, b)
        layers = [Image.frombytes("RGBA", ui.GRID, buf) for buf in (aa, bb)]
        enabled = native_blit.available()
        if enabled:
            fast = native_blit.prepare_paging(
                a.tobytes(), b.tobytes(), direction, layers=(aa, bb, sky)
            )
        for p in (0.09, 0.33, 0.5, 0.68, 0.95):
            dx = round(640 * motion._smooth(p)) * direction
            want = Image.frombytes("RGB", ui.GRID, sky)
            for image, x in zip(layers, (-dx, direction * 640 - dx)):
                want.paste(image, (x, 0), image)
            frame = motion.paging(a, b, direction, p).crop((0, 122, 640, 387))
            self.assertIsNone(ImageChops.difference(frame, want).getbbox())
            if enabled:
                raw = fast(p)[122 * 1920 : 387 * 1920]
                self.assertEqual(len(raw), len(sky))
                self.assertTrue(raw == want.tobytes())

    def test_all_themes_and_partial_page(self):
        for self.ui.theme in range(4):
            a, b = [self.ui.draw(self.apps, p) for p in (0, 1)]
            self.assertIs(a.info["wall"], b.info["wall"])
            self.check(a, b, 1)
            self.check(b, a, -1)

    def test_paused_badge_moves_and_clean_layer_is_unchanged(self):
        a = self.ui.draw(self.apps)
        saved = a.info["icons"]
        marked = ui.resume_card(a)
        self.assertIs(a.info["icons"], saved)
        self.assertTrue(marked.info["icons"] != saved)
        self.check(marked, self.ui.draw(self.apps, 1), 1)

    def test_press_only_moves_foreground(self):
        a = self.ui.draw(self.apps)
        pressed = motion.pressed(a, (16, 122, 159, 247))
        self.assertTrue(
            a.crop((16, 122, 45, 247)).tobytes() == pressed.crop((16, 122, 45, 247)).tobytes()
        )
        self.assertTrue(a.tobytes() != pressed.tobytes())

    def test_volatile_overview(self):
        with TemporaryDirectory() as d:
            folder = Path(d)
            for app in self.apps:
                overview.record(folder, app["id"])
            overview.record(folder, "minicpm_go")
            overview.record(folder, "../outside")
            self.assertEqual(len(overview.read(folder)), 9)
            home = overview.Overview(self.ui, {a["id"]: a for a in self.apps}, folder, True)
            self.assertEqual(home.release(103, 210, 0, 0, 1), ("open", "minicpm_go"))
            one = home.draw()
            self.assertEqual(home.release(111, 232, -104, 0, 121), ("stay", None))
            self.check(one, home.draw(), 1)
            self.assertEqual(home.page, 1)
            self.assertEqual(home.release(112, 244, 0, -120, 123), ("stay", None))
            self.assertEqual(len(overview.read(folder)), 8)
            self.assertEqual(home.release(117, 468, 0, -80, 80), ("home", None))
            self.assertEqual(home.release(10, 244, 106, 1, 107), ("home", None))
            self.assertEqual(home.release(118, 7, 2, 95, 97), ("settings", None))
            home.release(529, 40, 0, 0, 3)
            self.assertEqual(overview.read(folder), [])
            self.assertEqual(home.release(110, 248, 0, 0, 3), ("stay", None))

    def test_overview_gestures(self):
        self.ui.draw(self.apps)
        self.assertEqual(self.ui.tap(320, 423), "@recent")
        self.ui.settings = True
        self.ui.draw(self.apps)
        self.assertEqual(self.ui.tap(292, 41), "@recent")

    def test_minute_changes_refresh_only_the_header(self):
        h = main.Host.__new__(main.Host)
        h.ui = self.ui
        h.apps = self.apps
        h.pages = {}
        h.page = 0
        h.pixels = []
        old = h.cached_page(0)[0]
        first = h.packed(old)
        b = h.cached_page(1)[0]
        second = h.packed(b)
        self.ui.clock = lambda: datetime(2026, 12, 19, 13, 13)
        with patch.object(h.ui, "draw", side_effect=AssertionError("grid regenerated")):
            self.assertIs(h.cached_page(0)[0], old)
            raw = h.packed(old)
            self.assertNotEqual(raw[: 122 * 1920], first[: 122 * 1920])
            self.assertTrue(raw[122 * 1920 :] == first[122 * 1920 :])
            self.assertIs(h.cached_page(1)[0], b)
            self.assertIsNot(h.packed(b), second)
        h.ui.theme = 3
        fresh = h.cached_page(0)[0]
        self.assertIsNot(fresh, old)
        self.assertEqual(h.pixels, [])
        self.assertEqual(len(h.pages), 1)

    def test_overlay_cat_spans(self):
        for size in (24, 32, 42, 48):
            for c in (3, 4):
                spans = overlay._sprite(3, size, False, True, "joy", 3, c)
                self.assertGreater(len(spans), size // 2)
                for start, line in spans:
                    y, x = divmod(start // c, 640)
                    self.assertLess(y, size)
                    self.assertLessEqual(x + len(line) // c, size)
                    if c == 4:
                        self.assertEqual(set(line[3::4]), {255})


if __name__ == "__main__":
    unittest.main()
