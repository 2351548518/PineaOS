"""Motion-only checks with a fake display, process supervisor and synthetic media."""

import sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import main, motion, pacing


class Motion20(unittest.TestCase):
    def test_pulses_only(self):
        background = bytes(range(256)) * 3600
        frame = Image.frombytes("RGB", (640, 480), background)
        for t in (0, 0.017, 0.5, 1.1, 2.18):
            self.assertEqual(motion.waiting_rgb(background, t), motion.waiting(frame, t).tobytes())
        with self.assertRaises(ValueError):
            motion.waiting_rgb(b"", 0.3)

    def test_release_is_monotonic_with_no_overshoot(self):
        for slope in (-5, 0, 0.3, 1, 1.5, 2.4, 22):
            positions = [motion.release(i / 100, slope) for i in range(101)]
            self.assertEqual(positions[0], 0)
            self.assertEqual(positions[-1], 1)
            self.assertEqual(positions, sorted(positions))
            self.assertLess(positions[-1] - positions[-2], 0.0004)
        self.assertLess(motion.release(0.1, 0), motion.release(0.1, 1.7))

    def test_settle_tracks_the_physical_pixels(self):
        for start, speed, cancel in (
            (300, 1400, False),
            (570, 0, False),
            (42, -50, True),
            (200, 0, False),
        ):
            render = []
            h = main.Host.__new__(main.Host)
            h.period = 1 / 59.27
            h.ui = SimpleNamespace()
            h.page = 0
            h.motion = motion
            h.drag = dict(
                x=start,
                v=speed,
                t=1.0,
                p=pacing.finger(start),
                direction=1,
                draw=None,
                fast=True,
                dest=1,
                im=Mock(),
                hits=[],
                band=None,
            )
            h.render = lambda f, d, p, b: render.append(round(640 * motion._smooth(p)))
            with (
                patch("pacing.time.monotonic", return_value=1.01),
                patch("pacing.timeline", return_value=(0.15, 0.34, 0.52, 0.85, 0.99)),
            ):
                h.settle(-start, 0.38)
            self.assertEqual([start, *render], sorted([start, *render], reverse=cancel))
            self.assertEqual(render[-1], 0 if cancel else 640)
            self.assertIsNone(h.drag)

    def test_cancelled_control_drag_doesnt_fetch_metrics(self):
        h = main.Host.__new__(main.Host)
        h.ui = SimpleNamespace(settings=False, shade=(None, b"z" * 921600))
        h.format = b"R"
        h.error = h.confirm = False
        h.buffer = b"x" * 921600
        h.period = 1 / 60
        h.home_image = Mock()
        h.scanout = h.paint_page = Mock()
        h.fill_shade = Mock()
        with patch("pacing.timeline", return_value=(0.3, 0.7)):
            for i, dy in enumerate((12, 25, 43, 40, 19)):
                h.pull_to(3, dy, 2 + i * 0.03)
            h.finish_pull(False)
        h.fill_shade.assert_not_called()
        self.assertIsNone(h.pull)

    def test_release_draws_before_polling_stats(self):
        for frames in ((), (0.18, 0.44, 0.8)):
            h = main.Host.__new__(main.Host)
            h.ui = SimpleNamespace(settings=False)
            h.period = 1 / 60
            h.buffer = b"x" * 921600
            h.pull = [
                h.buffer,
                None,
                SimpleNamespace(_hits=[1], metrics={"hz": 59}),
                b"s" * 921600,
                213,
                0,
            ]
            trace = []

            def populate():
                trace.append("read")
                h.pull[1] = object()
                h.pull[3] = b"l" * 921600

            h.fill_shade = populate
            h.scanout = lambda op, d, raw: trace.append(d)
            h.output = lambda op, d: trace.append(d)
            h.home_status = Mock()
            with patch("pacing.timeline", return_value=frames):
                h.finish_pull(True)
            self.assertEqual(trace.count("read"), 1)
            self.assertEqual(trace[-1], b"l" * 921600)
            if frames:
                self.assertEqual(trace[1], "read")
                self.assertTrue(213 * 1920 < trace[0].count(b"s") <= 250 * 1920)
            self.assertIsNone(h.pull)
            self.assertEqual(h.ui._hits, [1])

    def test_exit_before_sensor_cleanup(self):
        self._sensor_exit(False)

    def test_camera_shade_before_sensor_cleanup(self):
        self._sensor_exit(True)

    def test_home_doesnt_wait_for_camera_flush(self):
        self._sensor_exit(False, delayed=True)

    def test_shade_doesnt_wait_for_camera_flush(self):
        self._sensor_exit(True, delayed=True)

    def test_shade_before_first_prefetch(self):
        self._sensor_exit(True, delayed=True, cold=True)

    def test_animation_before_camera_lease_release(self):
        self._sensor_exit(False, handoff=True)

    def test_menu_pull_is_continuous_through_exit(self):
        self._sensor_exit(True, delayed=True, name="benchmark")

    def _sensor_exit(self, shade, delayed=False, cold=False, handoff=False, name="camera"):
        # Synthetic RGB is used only in this test. Never read the board camera.
        h = main.Host.__new__(main.Host)
        h.motion = motion
        h.calibrate = h.home_status = lambda: None
        panel = b"\x21\x56\x65" * 307200

        def home(paint):
            if h.ui.settings:
                h.home_image = Image.frombytes("RGB", (640, 480), panel)

        h.home = home
        h.ui = SimpleNamespace(settings=False, shade=(None, panel), warm=False, light=True)
        h.pages = {}
        h.openings = {"seed": object()}
        if cold:
            h.apps = []
            h.ui.shade = None
            h.ui.warm_shade = lambda apps: setattr(h.ui, "shade", (None, panel))
        h.period = 1 / 60
        h.ending = h.wait_lift = False
        h.Image = Image
        h.touch = SimpleNamespace(read=lambda: (0, 0, False))
        h.activity_page = False
        h.app = Mock()
        h.app.need_exit.return_value = False
        h.pixels = []
        h.standby = SimpleNamespace()
        h.tile_center = lambda name: (87, 168)
        h.home_image = Image.new("RGB", (640, 480), "green")
        card = Image.new("RGB", (640, 480), "white")
        h.card = lambda item: card
        green = h.home_image.tobytes()
        blue = b"\0\0\xff" * 307200
        h.blitter = SimpleNamespace(
            prepare_returning=lambda a, b, c: lambda t: b if t == 1 else a,
            prepare_opening=lambda a, b, c: lambda t: b.tobytes(),
        )
        h.image = SimpleNamespace(
            Format=SimpleNamespace(FMT_RGB888=0), from_bytes=lambda w, hh, f, d, copy: d
        )
        shown = []
        h.screen = SimpleNamespace(show=lambda d: shown.append((d[:3], d[-3:])))
        if handoff:

            class Closing:
                calls = 0

                def is_alive(self):
                    return self.calls < 3

                def join(self, timeout):
                    assert 0 < timeout <= 0.04
                    assert shown, "Missing early transition while releasing companion"
                    self.calls += 1

            h.confirm = h.error = False
            h.ui.banner = None
            h.buddy = SimpleNamespace(closing=Closing(), last_frame=None, opened=False)

        class Client:
            requests = 0
            ticks = 0
            covered = False
            resumed = parked = stopping = quick_settings = finished = leaving = False

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.before_cleanup = h.buffer

            def request_stop(self):
                self.stopping = True
                self.requests += 1

            def step(self, present, gate, timeout):
                if handoff:
                    assert h.buddy.closing is None, "Started before camera release"
                if self.stopping:
                    # The child is still finishing media writes before its E.
                    # A stale packet or a fresh finger must not restore a client.
                    self.ticks += 1
                    if self.ticks > 20:
                        raise AssertionError("Exit stalled")
                    self.covered = h.buffer == (panel if shade else green)
                    gate.touch.read = lambda: (320, 235, True)
                    assert not gate.read()[2], "Touch while media cleanup is running"
                    before = len(shown)
                    present(b"R", blue)
                    assert len(shown) == before, "Late frame reached display"
                    if not self.covered:
                        main.time.sleep(timeout)
                        return True
                    self.finished = True
                    return False
                present(b"R", blue)
                if name == "camera":
                    assert not h.openings, "Retained camera launch card"
                gate.sample()
                y, z = (7, 143) if shade else (468, 330)
                gate.touch.read = iter(
                    [(302, y, True), (304, z, True), (304, z, False), (304, z, False)]
                ).__next__
                for _ in range(4):
                    assert not gate.sample()[2], "Gesture leaked to camera UI"
                if delayed:
                    gate.touch.read = lambda: (320, 235, True)
                    return True
                self.finished = True
                return False

        c = Client()
        h.standby.take = lambda name: c
        with (
            patch.object(main, "update_status"),
            patch.object(main, "NEXT", Mock(exists=lambda: False)),
            patch("pacing.timeline", return_value=(0.5,)),
        ):
            h._hosted(dict(id=name))
        self.assertTrue(c.stopping)
        self.assertEqual(c.requests, 1)
        self.assertEqual(c.quick_settings, shade)
        if delayed:
            self.assertTrue(c.covered)
            if not cold:
                self.assertGreaterEqual(c.ticks, 2)
        self.assertEqual(c.before_cleanup, panel if shade else green)
        self.assertEqual(h.buffer, panel if shade else green)
        self.assertIsNone(h.current)
        after = shown[shown.index((blue[:3], blue[:3])) :]
        self.assertFalse(any(b"\xff" * 3 in corners for corners in after))
        if shade and not cold:
            self.assertIn((panel[:3], blue[:3]), after)


if __name__ == "__main__":
    unittest.main()
