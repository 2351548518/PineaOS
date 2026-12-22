"""Control surface redraw tests. No physical devices, images or live metrics."""

from datetime import datetime
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import quick_panel
import shade
from desktop_ui import Desktop


class PanelRefresh(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        timer = patch.object(shade, "time", SimpleNamespace(monotonic=lambda: self.now))
        timer.start()
        self.addCleanup(timer.stop)
        self.metrics = dict(
            available=330, celsius=51.0, ghz=1.2, hz=59.3, state="预热就绪  ·  点此刷新"
        )
        self.light = 75.0
        self.host = SimpleNamespace(
            ui=Desktop(),
            apps=[dict(id="camera", name="相机")],
            period=1 / 60,
            screen=SimpleNamespace(
                get_backlight=lambda: self.light, set_backlight=lambda v: setattr(self, "light", v)
            ),
            stats=Mock(side_effect=self.metrics.copy),
            buddy=None,
            home=Mock(),
            buffer=b"base",
            format=b"R",
            output=Mock(),
        )
        self.host.ui.clock = lambda: datetime(2026, 6, 1, 11, 35)
        self.sheet = shade.Sheet(self.host, Mock(), SimpleNamespace(state=[0] * 13))
        self.sheet.speaker = SimpleNamespace(
            read=lambda: 45, write=Mock(side_effect=AssertionError("Volume changed"))
        )
        self.sheet.present = Mock()

    def expand(self, app=False):
        s = self.sheet
        if app:
            s.bind(self.host.apps[0])
        s.open()
        s.rows = 480
        s.finish()
        self.assertTrue(s.notified)
        return s

    def refresh(self):
        self.now += 3.1
        self.sheet.tick()
        self.assertGreater(self.sheet.refresh_at, self.now)

    def test_warm_static_strips_without_placeholder_frame(self):
        # The regular idle_steps() API still returns a full preview to callers.
        for app in (None, self.host.apps[0]):
            self.sheet.bind(app)
            with patch.object(quick_panel, "_readings", None):
                self.sheet.prime()
            self.assertTrue(self.sheet.warmed)
            self.assertIsNone(self.sheet.steps)
            self.assertIsNone(self.sheet.pixels)
            self.assertTrue(self.sheet.draw())
            self.assertEqual(len(self.sheet.pixels), 640 * 480 * 3)

    def test_static_telemetry_resamples_without_render_or_flip(self):
        s = self.expand(True)
        first = s.pixels
        with patch.object(quick_panel, "render_plan", side_effect=AssertionError("redraw")):
            for i in range(1, 11):
                self.metrics.update(
                    celsius=51.0 + i * 0.004,
                    hz=59.3 - i * 0.004,
                    ghz=1.2 + i * 0.002,
                    available=330 + i * 0.05,
                )
                self.refresh()
                self.assertIs(s.pixels, first)
                self.assertEqual(s.metrics["celsius"], self.metrics["celsius"])
        self.assertEqual(self.host.stats.call_count, 11)
        s.present.assert_not_called()

    def test_alarm_at_rounded_threshold_still_redraws(self):
        self.metrics["celsius"] = 71.99
        s = self.expand()
        first = s.pixels
        self.metrics["celsius"] = 72.01
        self.refresh()
        s.present.assert_called_once_with(480)
        self.assertNotEqual(first, s.pixels)
        self.assertEqual(first[: 228 * 1920], s.pixels[: 228 * 1920])
        self.assertEqual(first[314 * 1920 :], s.pixels[314 * 1920 :])

    def test_theme_layout_and_status_changes_invalidate_stable_sheet(self):
        s = self.expand()
        for change in (
            lambda: self.host.apps.append(dict(id="minicpm_go")),
            lambda: setattr(self.host.ui, "theme", 3),
            lambda: setattr(self.host.ui, "warm", False),
            lambda: setattr(self.host.ui, "clock", lambda: datetime(2026, 6, 1, 11, 36)),
            lambda: self.metrics.update(state="会话已挂起"),
            lambda: self.metrics.update(available=None),
        ):
            first = s.pixels
            s.present.reset_mock()
            change()
            self.refresh()
            s.present.assert_called_once_with(480)
            self.assertNotEqual(first, s.pixels)
        self.assertEqual(s.hit(410, 418), "@refresh")
        self.assertEqual(s.hit(517, 418), "@jobs")

    def test_slider_updates_cache_and_external_reset_is_visible(self):
        s = self.expand(True)
        first = s.pixels
        s.light(320, force=True)
        self.assertNotEqual(first, s.pixels)
        s.present.reset_mock()
        self.refresh()
        s.present.assert_not_called()
        self.light = 75.0
        self.refresh()
        s.present.assert_called_once_with(480)
        self.assertEqual(s.pixels, first)

    def test_tap_remains_explicit_and_close_releases_state(self):
        s = self.expand(True)
        s.s[2:6] = [570, 262, 570, 262]
        self.assertEqual(s.hit(570, 262), "@metrics")
        s.tap()
        s.present.assert_called_once_with(480)
        s.rows = 0
        s.finish()
        self.assertIsNone(s.pixels)
        self.assertIsNone(s.panel_plan)
        self.host.output.assert_called_once_with(b"R", b"base")
        self.assertTrue(s.draw())
        s.bind()
        self.assertIsNone(s.pixels)
        self.assertIsNone(s.panel_plan)


if __name__ == "__main__":
    unittest.main()
