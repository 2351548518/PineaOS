"""Pacing checks run with a synthetic monotonic clock and no device access."""

import sys
from pathlib import Path
from unittest.mock import Mock, patch
import unittest
from tempfile import TemporaryDirectory
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pacing, main, motion, session, desktop_ui


class Cadence(unittest.TestCase):
    def test_report_and_fallback(self):
        with TemporaryDirectory() as d:
            f = Path(d) / "display_status"
            with patch.object(pacing, "VO", f):
                self.assertIsNone(pacing.refresh_rate())
                for hz in ("nan", "300", "bogus", "59.27"):
                    f.write_text(
                        "Other\nOFFLINE  DSI-DV-RG24   V0+G  687381  16906  " + hz + "(59 )"
                    )
                    self.assertEqual(pacing.refresh_rate(), 59.27 if hz == "59.27" else None)

    def test_timing_totals_for_cold_panel(self):
        with TemporaryDirectory() as d:
            f = Path(d) / "display_status"
            with patch.object(pacing, "VO", f):
                f.write_text(
                    "OFFLINE DSI-DV-RG24 V0+G 1 16906 0.00(0 ) 480 -510 -558 -588 640 -670 -680 -710 24750 N-N-N P"
                )
                self.assertAlmostEqual(pacing.refresh_rate(), 59.284, places=2)

    def test_elapsed_deadlines(self):
        now = [1.0]

        def wait(s):
            now[0] += s

        with (
            patch("pacing.time.monotonic", side_effect=lambda: now[0]),
            patch("pacing.time.sleep", side_effect=wait),
        ):
            seq = []
            for x in pacing.timeline(0.166, 1 / 59.27):
                seq.append((x, now[0]))
                wait(0.004)
            self.assertEqual(len(seq), 9)
            for i, (p, t) in enumerate(seq):
                self.assertAlmostEqual(t - 1, i / 59.27)
                self.assertAlmostEqual(p, (i + 1) / 10)
            seq = []
            for x in pacing.timeline(0.166, 1 / 59.27):
                seq.append(x)
                wait(0.043)
            self.assertLess(len(seq), 5)
            self.assertEqual(sorted(set(seq)), seq)
            self.assertLess(max(seq), 1)

    def test_event_wait(self):
        with patch("pacing.time.sleep") as nap:
            t = Mock()
            t.available.return_value = True
            pacing.wait_input(t, 85)
            t.available.assert_called_once_with(85)
            nap.assert_not_called()
            t.available.side_effect = TypeError()
            pacing.wait_input(t, 85)
            nap.assert_called_once_with(0.025)

    def test_linear_drag(self):
        for i in range(641):
            self.assertAlmostEqual(motion._smooth(pacing.finger(i)) * 640, i, places=5)

    def test_thermal_hysteresis(self):
        standby = session.Standby()
        standby.spare = Mock()
        standby.spare.proc.poll.return_value = None
        with (
            patch.object(standby, "memory", return_value=250),
            patch("session.pacing.temperature", side_effect=[73, 69, 64]),
            patch("session.Session") as spawn,
        ):
            for hot in (True, True, False):
                standby.after = 0
                standby.maintain()
                self.assertEqual(standby.hot, hot)
                self.assertEqual(standby.spare is None, hot)
            spawn.assert_called_once()

    def test_idle_is_the_only_reclaimable_worker(self):
        h = main.Host.__new__(main.Host)
        h.index = {"settings": dict(id="settings", name="settings", managed=False)}
        h.paint = h.ui = Mock()
        h.standby = session.Standby()
        spare = h.standby.spare = Mock()
        paused = h.standby.paused = Mock()
        h.handoff = Mock()
        h.confirm = None
        with patch("main.read_ahead"), patch("settings_surface.available", return_value=False):
            h.choose("settings")
        h.handoff.assert_called_once()
        self.assertTrue(h.handoff.call_args.args[0]["fast_return"])
        self.assertIsNone(h.confirm)
        spare.close.assert_called_once()
        paused.close.assert_not_called()
        self.assertIsNone(h.standby.spare)
        self.assertIs(h.standby.paused, paused)

    def test_cache_validation(self):
        with TemporaryDirectory() as d:
            f = Path(d) / "0.rgbz"
            key = "a" * 64
            for length in (299, 300, 301, 1024 * 1024):
                f.write_bytes(key.encode() + zlib.compress(bytes(length)))
                self.assertEqual(bool(desktop_ui._packed(f, (10, 10), key)), length == 300)
                self.assertIsNone(desktop_ui._packed(f, (10, 10), "x" * 64))
            f.write_bytes(key.encode() + zlib.compress(bytes(300)) + b"x")
            self.assertIsNone(desktop_ui._packed(f, (10, 10), key))

    def test_idle_reclaim_drops_distant_page_and_its_packed_pixels_once(self):
        h = main.Host.__new__(main.Host)
        h.calibrate = Mock()
        h.ui = Mock(settings=False, warm=True)
        h.standby = Mock(paused=False)
        h.paused_tile = False
        h.page = 0
        h.reclaim_at = 10.0
        h.collect_on_idle = True
        h.prefetch_at = 50.0
        first, second, far = object(), object(), object()
        h.pages = {(0,): (first, []), (1,): (second, []), (3,): (far, [])}
        h.pixels = [(first, b"a"), (far, b"c")]
        with (
            patch("main.time.monotonic", return_value=9.0) as timer,
            patch("gc.collect") as collect,
            patch("pacing.release_heap") as release,
        ):
            h.prefetch()
            self.assertEqual(len(h.pages), 3)
            release.assert_not_called()
            collect.assert_not_called()
            timer.return_value = 12.0
            h.prefetch()
            h.prefetch()
            self.assertEqual(list(h.pages), [(0,), (1,)])
            self.assertEqual(h.pixels, [(first, b"a")])
            collect.assert_called_once_with()
            release.assert_called_once_with()
            self.assertFalse(h.collect_on_idle)

    def test_drag_and_cancel(self):
        h = main.Host.__new__(main.Host)
        h.ui = Mock(settings=False, pages=2, page=0)
        h.error = h.confirm = False
        h.drag = h.blitter = None
        h.motion = motion
        h.page = 0
        h.paint = Mock()
        h.home_image = motion.Image.new("RGB", (640, 480), "white")
        new = motion.Image.new("RGB", (640, 480), "red")
        h.period = 1 / 60
        h.surface = Mock(return_value=(new, [(1, "next")]))
        with patch("pacing.timeline", return_value=[]):
            h.drag_to(200, 12, 0)
            h.settle(200, 0.2)
            self.assertEqual(h.page, 0)
            h.drag_to(-37, 2, 1)
            h.settle(-37, 0.3)
            self.assertEqual(h.page, 0)
            h.drag_to(-103, 2, 2)
            h.settle(-103, 0.12)
            self.assertEqual(h.page, 1)
            self.assertEqual(h.ui._hits, [(1, "next")])
            self.assertIs(h.home_image, new)
            self.assertIsNone(h.drag)
