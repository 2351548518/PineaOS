"""Control centre and live applications. Synthetic frames, no device access."""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import main
import shade
import native_blit
from desktop_ui import Desktop


class ModelWindow:
    """Small deterministic contact source for hosts without the Rust library.

    The native suite below runs the same integration cases through the real
    Rust recognizer and compositor, including velocity and timing logic.
    """

    def __init__(self):
        self.state = [0] * 13

    def event(self, x, y, down):
        s = self.state
        if not s[0]:
            if not down:
                return int(s[1])
            s[0] = 3 if s[1] else 1 if y < 24 else 2
            s[2:4] = [x, y]
        origin = s[0]
        if down:
            s[4:6] = [x, y]
        else:
            s[0] = 0
        if origin == 2:
            return 0
        dx, dy = s[4] - s[2], s[5] - s[3]
        if down:
            rows = max(0, min(480, (0 if origin == 1 else 480) + dy))
            if rows == s[7]:
                return 1
            s[7] = rows
            return 2
        if origin == 1:
            return 3 if dy >= 58 else 5
        if dy <= -58 or (s[2] < 22 and dx >= 60) or (s[2] >= 618 and dx <= -60):
            return 4
        return 7 if abs(dx) + abs(dy) < 22 else 6

    @staticmethod
    def rows(start, target, elapsed):
        return start + (target - start) * min(100, elapsed) // 100

    @staticmethod
    def compose(base, panel, rows):
        n = rows * 640 * 3
        return panel[-n:] + base[n:]


class MemoryDisplay:
    def __init__(self):
        self.changes = []
        self.last = None
        self.count = 0

    def get_backlight(self):
        return self.changes[-1] if self.changes else 50.0

    def set_backlight(self, value):
        self.changes.append(value)

    def show(self, raw):
        self.last = raw
        self.count += 1


class SheetCases:
    def setUp(self):
        self.now = 100.0
        timer = SimpleNamespace(
            monotonic=lambda: self.now, monotonic_ns=lambda: round(self.now * 1e9)
        )
        for module in (shade, native_blit):
            swap = patch.object(module, "time", timer)
            swap.start()
            self.addCleanup(swap.stop)
        h = self.host = main.Host.__new__(main.Host)
        h.screen = MemoryDisplay()
        h.image = SimpleNamespace(
            Format=SimpleNamespace(FMT_RGB888=0, FMT_RGBA8888=1),
            from_bytes=lambda w, ht, fmt, raw, copy: raw,
        )
        h.period = 1 / 60
        h.ui = Desktop()
        h.ui.clock = lambda: datetime(2026, 6, 1, 9, 15)
        h.apps = [dict(id="camera", name="相机")]
        h.stats = lambda: dict(available=330, total=638, celsius=51.0, ghz=1.2, hz=59.3)
        h.home = Mock(side_effect=AssertionError("Application dismissed by control centre"))
        h.queued = None
        self.events = []
        h.controls = self.sheet = shade.Sheet(h, self.events.append, self.window())
        self.sheet.speaker = SimpleNamespace(
            read=lambda: 45, write=Mock(side_effect=AssertionError("Volume changed"))
        )
        self.sheet.bind(h.apps[0])
        self.touch = (0, 0, False)
        self.gate = main.Gate(SimpleNamespace(read=lambda: self.touch))
        self.gate.controls = self.sheet
        self.gate.track = Mock()
        self.gate.enabled = True
        self.assertEqual(self.gate.sample(), (0, 0, 0))
        self.publish(12)

    def publish(self, v):
        # Same scanout and overlay ownership as an incoming camera frame.
        raw = bytes((v, 255 - v, 42)) * (640 * 480)
        self.host.output(b"R", raw)
        self.assertTrue(self.host.buffer is raw, "Latest client frame was discarded")
        return raw

    def feed(self, x, y, down=True):
        self.now += 0.032
        self.touch = (x, y, down)
        self.assertEqual(self.gate.sample(), (0, 0, 0))
        self.gate.track.assert_not_called()

    def lift(self):
        # Some drivers send zeroes on finger up.
        self.feed(0, 0, False)

    def settle(self):
        for _ in range(15):
            if self.sheet.target is None:
                return
            self.now += 0.02
            self.sheet.tick()
        self.fail("Transition did not finish")

    def expand(self):
        self.feed(317, 8)
        self.feed(315, 61)
        self.feed(312, 173)
        self.lift()
        self.settle()
        self.assertTrue(self.sheet.notified)
        self.assertEqual(self.sheet.rows, 480)
        self.assertEqual(self.events, ["shade camera"])

    def collapse(self):
        self.feed(310, 469)
        self.feed(309, 413)
        self.feed(312, 289)
        self.lift()

    def restored(self, latest):
        self.assertFalse(self.sheet.busy)
        self.assertTrue(self.sheet.pixels is None, "Sheet retained the overlay")
        self.assertTrue(self.host.panel_frame is None, "Host retained the overlay")
        self.assertTrue(self.host.screen.last is latest, "Stale foreground after collapse")
        self.assertIsNone(self.host.queued)
        self.assertEqual(self.events, ["shade camera", "active camera"])
        self.host.home.assert_not_called()

    def test_covered_updates_and_final_animation_use_latest_frame(self):
        self.expand()
        shown = self.host.screen.last
        count = self.host.screen.count
        for value in (22, 33, 44, 55):
            self.publish(value)
            self.assertTrue(self.host.screen.last is shown, "Background app covered the sheet")
            self.assertEqual(self.host.screen.count, count)
        self.collapse()
        self.assertIsNotNone(self.sheet.target)
        latest = self.publish(66)
        self.assertTrue(self.host.screen.last is not latest, "Background app interrupted collapse")
        self.settle()
        self.restored(latest)

    def test_late_contact_cannot_leak_through_close(self):
        self.expand()
        self.collapse()
        self.feed(316, 250)
        self.settle()
        self.assertFalse(self.sheet.visible)
        self.assertTrue(self.sheet.block)
        self.feed(330, 340)
        self.lift()
        self.restored(self.host.buffer)
        self.touch = (295, 275, True)
        self.assertEqual(self.gate.sample(), self.touch)
        self.gate.track.assert_called_once_with(*self.touch)

    def test_vertical_swipe_from_brightness_does_not_write(self):
        self.expand()
        self.assertEqual(self.sheet.hit(240, 112), "@brightness")
        for x, y in ((240, 112), (245, 102), (250, 61), (253, 19)):
            self.feed(x, y)
        self.lift()
        self.settle()
        self.restored(self.host.buffer)
        self.assertEqual(self.host.screen.changes, [])

    def test_horizontal_slider_controls_only_virtual_display(self):
        self.expand()
        # Thumb centres x=169..504 span 10..100. Leave the rail vertically
        # after acquiring the horizontal gesture. Keep its original owner.
        for x, y in ((170, 104), (200, 102), (320, 118), (430, 154)):
            self.feed(x, y)
        self.lift()
        self.settle()
        self.assertTrue(self.sheet.visible)
        self.assertEqual(self.sheet.rows, 480)
        self.assertGreaterEqual(len(self.host.screen.changes), 2)
        self.assertEqual(self.host.screen.get_backlight(), 80.0)
        self.assertEqual(self.sheet.metrics["brightness"], 80)
        self.assertFalse(self.sheet.drag_light)
        self.collapse()
        self.settle()
        self.restored(self.host.buffer)

    def test_reserved_side_swipe_crossing_slider_does_not_write(self):
        self.expand()
        self.feed(20, 102)
        self.feed(78, 102)
        self.feed(196, 99)
        self.lift()
        self.settle()
        self.restored(self.host.buffer)
        self.assertEqual(self.host.screen.changes, [])

    def test_physical_back_consumes_press_until_lift(self):
        self.expand()
        self.feed(331, 265)
        self.assertTrue(self.sheet.back())
        self.settle()
        self.feed(364, 280)
        self.lift()
        self.restored(self.host.buffer)
        self.assertFalse(self.sheet.back())

    def test_cancelled_pull_keeps_foreground_without_state_churn(self):
        self.feed(230, 8)
        self.feed(230, 28)
        latest = self.publish(123)
        self.lift()
        self.settle()
        self.assertFalse(self.sheet.busy)
        self.assertEqual(self.events, [])
        self.assertTrue(self.host.screen.last is latest, "Stale foreground after cancelled pull")


class SheetModel(SheetCases, unittest.TestCase):
    window = ModelWindow


@unittest.skipUnless(hasattr(native_blit._lib, "pinea_window_event"), "Requires native window ABI")
class SheetNative(SheetCases, unittest.TestCase):
    window = native_blit.Window


if __name__ == "__main__":
    unittest.main()
