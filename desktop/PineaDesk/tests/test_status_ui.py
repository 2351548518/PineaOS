"""Desktop link indicators using simulated values. No network, power bus or sensors."""

from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import desktop_ui as ui
import buddy_ui


class LinkStatus(unittest.TestCase):
    def setUp(self):
        self.ui = ui.Desktop()
        self.ui.clock = lambda: datetime(2026, 12, 19, 10, 18)
        self.apps = [dict(id="app" + str(i), name="应用", icon="", managed=True) for i in range(12)]
        ui._link_tile.cache_clear()
        self.addCleanup(ui._link_tile.cache_clear)

    def test_immutable_header_reuses_clock_within_minute(self):
        self.assertEqual(self.ui.link_status, (None, False, -2))
        with patch.object(self.ui, "_header", wraps=self.ui._header) as draw:
            self.ui.refresh_banner()
            old = self.ui.banner[1]
            snapshot = old.tobytes()
            self.ui.link_status = (99, False, 4)
            self.ui.refresh_banner()
            new = self.ui.banner[1]
            self.assertIsNot(old, new)
            self.assertEqual(self.ui.banner[0][-1], self.ui.link_status)
            self.assertTrue(snapshot == old.tobytes())
            bounds = ImageChops.difference(old, new).getbbox()
            self.assertTrue(bounds and bounds[0] >= 558 and bounds[2] <= 618)
            self.assertTrue(bounds[1] >= 25 and bounds[3] <= 93)
            self.ui.refresh_banner()
            self.assertIs(self.ui.banner[1], new)
            draw.assert_called_once()
            self.ui.clock = lambda: datetime(2026, 12, 19, 10, 19)
            self.ui.refresh_banner()
            self.assertEqual(draw.call_count, 2)
            self.assertIsNot(self.ui.banner[1], new)

    def test_four_strengths_disconnected_unknown_and_power_are_independent(self):
        def fan(tile):
            return tile.crop((0, 0, 60, 33)).tobytes()

        def battery(tile):
            return tile.crop((0, 35, 60, 68)).tobytes()

        radios = [ui._link_tile(99, False, v) for v in range(-2, 5)]
        self.assertEqual(len(set(map(fan, radios))), 7)
        self.assertEqual(len(set(map(battery, radios))), 1)
        colors = []
        for n in range(1, 5):
            pixels = ui._link_tile(99, False, n).crop((0, 0, 60, 33)).getdata()
            colors.append(sum(1 for r, g, b in pixels if r < 80 and g < 110 and b < 140))
        self.assertTrue(all(a < b for a, b in zip(colors, colors[1:])))
        powers = [
            ui._link_tile(n, charging, 4)
            for charging in (False, True)
            for n in (0, 1, 9, 19, 20, 21, 88, 99, 100, None)
        ]
        self.assertEqual(len(set(map(fan, powers))), 1)
        self.assertEqual(len(set(map(battery, powers))), len(powers))
        for bad in (-1, True, 101, "99", None):
            self.assertTrue(
                ui._link_tile(bad, False, 2).tobytes() == ui._link_tile(None, False, 2).tobytes()
            )
        self.assertLessEqual(ui._link_tile.cache_info().currsize, 4)

    def test_card_geometry_digit_bounds_and_warning_colors(self):
        for value in (None, 0, 1, 10, 20, 21, 50, 99, 100):
            for charging in (False, True):
                tile = ui._link_tile(value, charging, 4)
                self.assertEqual(tile.size, (60, 68))
                # Text and charging glyph must have a high contrast interior.
                inside = tile.crop((5, 39, 50, 62))
                self.assertGreater(sum(1 for r, g, b in inside.getdata() if min(r, g, b) > 232), 8)
                red, green, blue = tile.getpixel((5, 49))
                if charging:
                    self.assertGreater(green, red)
                elif value is not None and value <= 20:
                    self.assertGreater(red, green)
                else:
                    self.assertGreater(blue, red)
                for y in (38, 62):
                    self.assertLess(max(tile.getpixel((28, y))), 214)

    def test_all_themes_pages_and_pets_leave_status_visible(self):
        self.ui.link_status = (89, False, 3)
        for theme in range(4):
            self.ui.theme = theme
            p0, p1 = self.ui.draw(self.apps, 0), self.ui.draw(self.apps, 1)
            box = (547, 10, 630, 106)
            original = p0.crop(box).tobytes()
            self.assertEqual(original, p1.crop(box).tobytes())
            self.assertEqual(self.ui.target_at(588, 32), ":settings")
            self.assertEqual(self.ui.target_at(588, 78), ":settings")
            self.assertIsNone(self.ui.target_at(544, 55))
            for skin in range(6):
                pic = buddy_ui.render(
                    self.ui.banner[1],
                    status="on",
                    cloud=True,
                    opened=False,
                    message="你好。要一起玩吗？",
                    source="local",
                    pose="wave",
                    frame=3,
                    skin=skin,
                    quota=120,
                )
                self.assertTrue(pic.crop(box).tobytes() == original)
        self.assertFalse(self.ui.settings)
        self.ui.tap(588, 78)
        self.assertTrue(self.ui.settings)


if __name__ == "__main__":
    unittest.main()
