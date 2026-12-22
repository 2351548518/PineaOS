"""Control center preheating, immutable artwork and live counters. No device SDK."""

from copy import copy
from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import desktop_ui as ui


class ShadeCacheTest(unittest.TestCase):
    def setUp(self):
        self.d = ui.Desktop()
        self.d.clock = lambda: datetime(2026, 12, 21, 9, 40)
        self.apps = [
            dict(id="tool" + str(i), name="测试", managed=True, icon="") for i in range(14)
        ]
        self.apps.extend(
            [
                dict(id="minicpm_go", name="Go", managed=True, icon=""),
                {},
                dict(id=""),
                dict(id=":theme:3"),
                dict(id="@jobs"),
            ]
        )

    def test_prime_is_side_effect_free_and_never_resolves_apps(self):
        d = self.d
        d.draw(self.apps[:12], 1)
        before = vars(d).copy()
        targets = d._hits.copy()
        with (
            patch.object(ui, "_app_icon", side_effect=AssertionError("read icon")),
            patch.object(ui, "_route", side_effect=AssertionError("queried app")),
            patch.object(ui, "_panorama", side_effect=AssertionError("loaded panorama")),
        ):
            d.warm_shade(self.apps)
        self.assertEqual(d._hits, targets)
        for name, value in before.items():
            if name != "shade":
                self.assertIs(getattr(d, name), value, name)
        primed = d.shade
        self.assertIsInstance(primed[1], bytes)
        self.assertEqual(len(primed[1]), 640 * 480 * 3)
        self.assertIsInstance(primed[2], tuple)
        with patch.object(ui, "_gradient", side_effect=AssertionError("redrew wallpaper")):
            d.warm_shade(iter(self.apps))
            preview = copy(d)
            preview.settings = True
            preview.draw(self.apps)
            self.assertIs(preview.shade, primed)
            self.assertEqual(preview.target_at(476, 404), "@jobs")
            self.assertEqual(d._hits, targets)
            self.assertEqual(d.page, 1)
            self.assertFalse(d.settings)
            self.assertFalse(d.has_go)

    def test_outputs_and_controls_are_not_shared(self):
        d = self.d
        d.settings = True
        first = d.draw(self.apps)
        old = first.tobytes()
        first.paste("#FF0000", (0, 0, 640, 480))
        d._hits.clear()
        second = d.draw(self.apps)
        self.assertEqual(second.tobytes(), old)
        for x, y, name in (
            (54, 43, ":settings"),
            (450, 55, "@warm"),
            (223, 397, "@refresh"),
            (511, 386, "@jobs"),
            (625, 436, None),
        ):
            self.assertEqual(d.target_at(x, y), name)
        for i in range(5):
            self.assertEqual(
                d.target_at(44 + i * 123, 302), ":theme:" + ("auto" if not i else str(i - 1))
            )
        self.assertEqual(d.target_at(294, 47), "@recent")
        self.assertEqual(len(d._hits), 10)
        d.shade = None
        self.assertEqual(d.draw(self.apps).tobytes(), old)

    def test_only_numbers_status_and_memory_bar_are_live(self):
        d = self.d
        d.settings = True
        base = d.draw(self.apps)
        template = d.shade
        d.metrics = dict(available=122, total=480, ghz=0.8, celsius=79, hz=59.9, state="预热中")
        with (
            patch.object(ui, "_text", wraps=ui._text) as draw,
            patch.object(ui, "_gradient", side_effect=AssertionError("redrew wallpaper")),
        ):
            warm = d.draw(self.apps)
        self.assertIs(d.shade, template)
        self.assertEqual(
            [call.args[3] for call in draw.call_args_list],
            ["122 MiB", "0.8 GHz", "79.0 °C", "59.9 Hz", "预热中"],
        )
        self.assertEqual(warm.getpixel((59, 173)), (255, 188, 122))
        d.metrics.update(available=287, total=480, celsius=57, state="预热就绪")
        cool = d.draw(self.apps)
        self.assertEqual(cool.getpixel((59, 173)), (116, 229, 194))
        self.assertIs(d.shade, template)
        l, t, r, b = ImageChops.difference(cool, warm).getbbox()
        self.assertGreaterEqual(t, 125)
        self.assertLess(b, 225)
        d.metrics = {}
        self.assertEqual(base.tobytes(), d.draw(self.apps).tobytes())

    def test_changing_stats_after_warmup_uses_only_cached_masks(self):
        d = self.d
        d.settings = True
        d.warm_shade(self.apps)
        d.metrics = dict(
            available=335, total=638, celsius=49.2, ghz=1.2, hz=59.3, state="预热就绪  ·  点此刷新"
        )
        with patch.object(ui, "_font", side_effect=AssertionError("font rasterized on pull")):
            first = d.draw(self.apps)
            d.metrics.update(available=57, celsius=80.0)
            second = d.draw(self.apps)
        self.assertNotEqual(first.tobytes(), second.tobytes())
        self.assertLessEqual(ui._meter_piece.cache_info().currsize, 18)
        for x in (97, 246, 395, 544):
            area = second.crop((x - 68, 126, x + 68, 167))
            self.assertGreater(len(area.getcolors(2048)), 2)
        self.assertEqual(second.getpixel((49, 173)), (255, 188, 122))

    def test_static_changes_replace_one_template(self):
        d = self.d
        d.settings = True
        d.warm_shade(self.apps)

        def changed():
            previous = d.shade
            d.draw(self.apps)
            self.assertIsNot(d.shade, previous)
            self.assertNotEqual(d.shade[1], previous[1])

        d.clock = lambda: datetime(2026, 12, 21, 23, 40)
        changed()
        d.theme = 3
        changed()
        d.light = True
        changed()
        d.warm = False
        changed()
        d.save_failed = True
        changed()
        self.apps[14]["id"] = "tool14"
        changed()
        self.assertEqual(d.target_at(474, 398), ":settings")
        self.apps.pop(0)
        changed()
        d.settings = False
        d.theme = 1
        d.draw(self.apps)
        self.assertIsNone(d.shade)


if __name__ == "__main__":
    unittest.main()
