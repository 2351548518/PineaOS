"""No board access. Guard the design's dynamic readings, hit regions and cache cost."""

from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import desktop_ui
import quick_panel as q


class Controls42(unittest.TestCase):
    def setUp(self):
        self.ui = desktop_ui.Desktop()
        self.ui.clock = lambda: datetime(2026, 12, 20, 10, 18)
        self.apps = [{"id": "minicpm_go"}]
        self.m = dict(
            available=253,
            ghz=1.2,
            celsius=52,
            hz=59.3,
            brightness=68,
            volume=42,
            link_status=(99, False, 4),
        )

    def render(self, source=None, **changes):
        return q.render(self.ui, self.apps, source, dict(self.m, **changes))[0]

    def test_same_controls_desktop_and_app(self):
        home = self.render()
        controls = home.crop((0, 68, 640, 400)).tobytes()
        for source in ("MiniCPM Go", "设置", "@" * 200):
            app = self.render(source)
            self.assertTrue(controls == app.crop((0, 68, 640, 400)).tobytes())
            self.assertTrue(
                home.crop((0, 0, 640, 68)).tobytes() != app.crop((0, 0, 640, 68)).tobytes()
            )
            self.assertTrue(
                home.crop((0, 400, 640, 480)).tobytes() != app.crop((0, 400, 640, 480)).tobytes()
            )

    def test_clock_and_link_are_isolated(self):
        first = self.render()
        variants = set()
        for radio in range(-2, 5):
            candidate = self.render(link_status=(99, False, radio))
            variants.add(candidate.crop((539, 18, 568, 50)).tobytes())
            self.assertTrue(
                candidate.crop((0, 68, 640, 480)).tobytes()
                == first.crop((0, 68, 640, 480)).tobytes()
            )
        self.assertEqual(len(variants), 7)
        values = [(100, True), (100, False), (0, False), (16, False), (None, False)]
        powers = {
            self.render(link_status=(n, c, 4)).crop((568, 18, 640, 50)).tobytes() for n, c in values
        }
        self.assertEqual(len(powers), len(values))
        self.assertTrue(
            self.render(link_status=None).tobytes()
            == self.render(link_status=(101, True, 8)).tobytes()
        )
        self.ui.clock = lambda: datetime(2026, 12, 20, 10, 19)
        l, t, r, b = ImageChops.difference(first, self.render()).getbbox()
        self.assertTrue(440 <= l < r <= 520 and 0 <= t < b <= 68)

    def test_drag_emphasises_only_one_rail_and_readout(self):
        resting = self.render()
        for actuator, y in (("brightness", 103), ("volume", 182)):
            drag = self.render(drag=actuator)
            self.assertTrue(drag.tobytes() == self.render(drag="@" + actuator).tobytes())
            l, t, r, b = ImageChops.difference(resting, drag).getbbox()
            self.assertTrue(145 <= l < r <= 609 and y - 22 <= t < b <= y + 22)
            self.assertNotEqual(drag.getpixel((220, y - 19)), resting.getpixel((220, y - 19)))
        silent = self.render(volume=0)
        self.assertTrue(
            silent.crop((28, 156, 80, 208)).tobytes() != resting.crop((28, 156, 80, 208)).tobytes()
        )
        for bad in (None, -1, 101, float("nan")):
            self.assertTrue(
                self.render(volume=bad, drag="volume").tobytes()
                == self.render(volume=None).tobytes()
            )

    def test_no_fonts_on_drag_and_unchanged_row_is_a_cache_hit(self):
        q._piece.cache_clear()
        list(q.idle_steps(self.ui, iter(self.apps), "设置", assemble=False))
        q.render_rgb(self.ui, self.apps, "设置", self.m)
        prior = q._brightness.cache_info()
        with (
            patch.object(q, "_font", side_effect=AssertionError("Unexpected font access")),
            patch.object(desktop_ui, "_font", side_effect=AssertionError("Unexpected font access")),
            patch.object(
                q, "_gradient", side_effect=AssertionError("Unexpected background rebuild")
            ),
        ):
            for volume in range(101):
                q.render_rgb(self.ui, self.apps, "设置", dict(self.m, volume=volume, drag="volume"))
        self.assertEqual(q._brightness.cache_info().hits - prior.hits, 101)
        self.assertEqual(q._brightness.cache_info().misses, prior.misses)
        self.assertEqual(q._volume.cache_info().currsize, 1)
        self.assertLessEqual(q._piece.cache_info().currsize, 38)

    def test_hit_coordinates_aligned_with_all_levels(self):
        for action, key, lo, y in [
            ("@brightness", "brightness", 10, 103),
            ("@volume", "volume", 0, 182),
        ]:
            for n in range(lo, 101):
                x = 169 + round((n - lo) * 335 / (100 - lo))
                row = q._brightness(n, False) if lo else q._volume(n, False)
                i = (35 * 640 + x) * 3
                self.assertEqual(row[i : i + 3], bytes((19, 47, 59)), (key, n))
                hits = [name for (l, t, r, b), name in q._CONTROLS if l <= x < r and t <= y < b]
                self.assertEqual(hits, [action])
                self.assertEqual(lo + round((x - 169) * (100 - lo) / 335), n)


if __name__ == "__main__":
    unittest.main()
