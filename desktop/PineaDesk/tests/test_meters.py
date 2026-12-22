"""Device-free inputs for the board's fuel gauge, link and cached page updates."""

from datetime import datetime
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import desktop_ui
import main
import pacing


class Sensors(unittest.TestCase):
    def test_capacity_and_power_status(self):
        for raw, mode, expected in [
            ("0", "Discharging", (0, False)),
            ("99", "Charging", (99, True)),
            ("100", "Full", (100, False)),
            ("99", "Not charging", (99, False)),
            ("-1", "Charging", (None, False)),
            ("101", "Unknown", (None, False)),
            ("", "Charging", (None, False)),
        ]:
            with self.subTest(raw=raw, mode=mode):
                data = f"POWER_SUPPLY_STATUS={mode}\nPOWER_SUPPLY_CAPACITY={raw}\n".encode()
                with patch.object(pacing, "_sample", return_value=data):
                    self.assertEqual(pacing.battery(), expected)
        for data in (b"", b"POWER_SUPPLY_PRESENT=0\nPOWER_SUPPLY_CAPACITY=95"):
            with patch.object(pacing, "_sample", return_value=data):
                self.assertEqual(pacing.battery(), (None, False))

    def test_network_distinguishes_down_link_and_uncertain(self):
        def level(state, carrier, rssi, previous=-2):
            data = {
                pacing.WLAN / "carrier": carrier,
                pacing.WLAN / "operstate": state,
                pacing.WIRELESS: b" wlan1: 0000 70. -33. -256\n wlan0: 0000 70. "
                + rssi
                + b". -256 0",
            }
            with patch.object(pacing, "_sample", side_effect=data.__getitem__):
                return pacing.wifi_level(previous)

        self.assertEqual(level(b"down", b"1", b"-30"), 0)
        self.assertEqual(level(b"up", b"0", b"-31"), 0)
        self.assertEqual(level(b"", b"", b"-30"), -2)
        self.assertEqual(level(b"unknown", b"1", b"-35"), 4)
        for dbm, expected in [
            (-79, 1),
            (-78, 2),
            (-67, 3),
            (-55, 4),
            (0, -1),
            (-256, -1),
            ("?", -1),
        ]:
            self.assertEqual(level(b"up", b"1", str(dbm).encode()), expected)
        for dbm, previous, expected in [
            (-56, 4, 4),
            (-58, 4, 3),
            (-55, 3, 3),
            (-53, 3, 4),
            (-90, 4, 1),
        ]:
            self.assertEqual(level(b"up", b"1", str(dbm).encode(), previous), expected)

    def test_cost_is_bounded_when_frames_repeat(self):
        with (
            patch.object(pacing, "battery", side_effect=[(99, False), (100, True)]) as power,
            patch.object(pacing, "wifi_level", side_effect=[4, 3, 0, 4]) as link,
        ):
            meters = pacing.HomeMeters()
            samples = [meters.poll(t) for t in (0, 1.99, 2, 9.99, 12)]
            self.assertEqual(
                samples,
                [(99, False, 4), (99, False, 4), (99, False, 3), (99, False, 0), (100, True, 4)],
            )
            self.assertEqual((power.call_count, link.call_count), (2, 4))


class Display(unittest.TestCase):
    def setUp(self):
        h = self.h = main.Host.__new__(main.Host)
        h.ui = desktop_ui.Desktop()
        h.ui.clock = lambda: datetime(2026, 12, 19, 10, 18)
        h.apps = [dict(id=f"demo{i}", name="应用", icon="", managed=True) for i in range(12)]
        h.page = 0
        h.standby = SimpleNamespace(paused=None)
        h.pixels = []
        h.pages = {}
        h.current = h.confirm = None
        h.ending = h.error = False
        h.meters = Mock()
        h.meters.poll.return_value = (99, False, 4)
        h.last_clock = 1
        h.prefetch = Mock()
        h.paint_page = Mock()
        h.buddy = SimpleNamespace(opened=False, picture=lambda base: base.copy(), last_frame=None)
        self.assertTrue(h.update_meters())
        h.home_image, h.ui._hits = h.surface(0)

    @patch.object(main.time, "time", return_value=65)
    def test_refresh_both_pages_and_pet_without_repainting_icons(self, _):
        h = self.h
        old = h.packed(h.home_image)
        other = h.packed(h.surface(1)[0])
        banner = h.band()
        h.idle27()
        h.paint_page.assert_not_called()
        h.meters.poll.return_value = (89, True, 0)
        with patch.object(h.ui, "draw", side_effect=AssertionError("unnecessary page render")):
            h.idle27()
            h.paint_page.assert_called_once_with(h.home_image, refresh=True)
            self.assertTrue(h.band() != banner)
            for before, after in (
                (old, h.packed(h.home_image)),
                (other, h.packed(h.surface(1)[0])),
            ):
                self.assertTrue(before != after)
                self.assertTrue(before[len(banner) :] == after[len(banner) :])
                self.assertTrue(after[: len(banner)] == h.band())
        h.idle27()
        self.assertEqual(h.paint_page.call_count, 1)

    @patch.object(main.time, "time", return_value=65)
    def test_controls_take_priority_over_status_updates(self, _):
        h = self.h
        h.controls = Mock(busy=False)
        for y in (32, 78):
            h.released(586, y, 0, 0, 0.08)
        self.assertEqual(h.controls.open.call_count, 2)
        h.meters.poll.reset_mock()
        h.controls.busy = True
        h.idle27()
        h.controls.busy = False
        h.buddy.opened = True
        h.idle27()
        h.buddy.opened = False
        h.current = "app"
        h.idle27()
        h.meters.poll.assert_not_called()
        h.paint_page.assert_not_called()


if __name__ == "__main__":
    unittest.main()
