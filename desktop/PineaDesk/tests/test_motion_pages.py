"""Real 640x480 page surfaces with an in-memory display and a fixed companion clock."""

from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch, Mock
from tempfile import TemporaryDirectory
from datetime import datetime
import sys, unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import main, buddy, buddy_ui, desktop_ui, motion, pacing, native_blit

TOP = 640 * 122 * 3


class PageMotion(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sent = []
        h = self.h = main.Host.__new__(main.Host)
        h.drag = h.confirm = h.current = h.error = None
        h.ending = h.wait_lift = False
        h.motion = motion
        h.image = SimpleNamespace(
            Format=SimpleNamespace(FMT_RGB888=1), from_bytes=lambda a, b, c, s, copy: s
        )
        h.screen = SimpleNamespace(show=lambda raw: self.sent.append(raw[:TOP]))
        h.period = 1 / 59.27
        h.blitter = None
        h.apps = [dict(id=f"a{i}", name=f"App {i}", managed=False) for i in range(16)]
        h.index = {a["id"]: a for a in h.apps}
        h.ui = desktop_ui.Desktop()
        h.ui.clock = lambda: datetime(2026, 12, 19, 10, 14)
        h.ui.theme = 1
        h.ui.draw(h.apps)
        h.standby = SimpleNamespace(paused=None)
        h.page = 0
        h.pixels = []
        h.pages = {}
        h.buffer = None
        h.buddy = buddy.Buddy(Path(tmp.name), clock=lambda: 3.0)
        h.buddy.tick = lambda: None
        h.buddy.mode = "local"
        h.buddy.status = "on"
        h.home_status = lambda: None
        h.stats = lambda: dict(available=210, total=450, ghz=1.2)
        h.home()

    def check_gesture(self, amount):
        h = self.h
        before = h.pet_header
        expected = h.page + (1 if amount > 160 else 0)
        with (
            patch.object(buddy_ui, "render", wraps=buddy_ui.render) as paint,
            patch.object(pacing, "timeline", return_value=[0.25, 0.50, 0.75]),
        ):
            h.highlight(51, 170, 0.04)
            h.drag_to(-20, 2, 1)
            h.drag_to(-amount, 2, 1.03)
            h.settle(-amount, 0.32)
            count = len(self.sent)
            h.companion_tick()
            self.assertEqual(len(self.sent), count)
            paint.assert_not_called()
        self.assertEqual(h.page, expected)
        self.assertGreater(count, 5)
        self.assertTrue(all(frame == before for frame in self.sent))
        self.assertEqual(h.buffer, h.home_image.tobytes())
        self.assertNotEqual(h.buffer[:TOP], before)

    def test_static_pet_entire_slide(self):
        self.check_gesture(265)

    def test_static_pet_cancel(self):
        self.check_gesture(41)

    @unittest.skipUnless(native_blit.available(), "Native host library not built")
    def test_static_pet_native(self):
        self.h.blitter = native_blit
        self.check_gesture(345)

    def test_message_invalidates_once(self):
        h = self.h
        first = h.pet_header
        h.buddy.message = "你好"
        h.buddy.expire = 100
        n = len(self.sent)
        h.companion_tick()
        h.companion_tick()
        self.assertEqual(len(self.sent), n + 1)
        self.assertNotEqual(h.pet_header, first)
        self.assertEqual(h.buffer, h.home_image.tobytes())

    def test_control_cancel_and_commit(self):
        h = self.h
        h.ui.warm_shade(h.apps)
        original = h.buffer
        with patch.object(pacing, "timeline", return_value=[0.33, 0.66]):
            h.pull_to(0, 16, 1.0)
            self.assertIsNone(h.pull[1])
            h.finish_pull(False)
            self.assertEqual(h.buffer, original)
            self.assertEqual(h.visible_buffer[:TOP], h.pet_header)
            h.pull_to(1, 160, 2.0)
            h.finish_pull(True)
            self.assertTrue(h.ui.settings)
            self.assertEqual(h.ui.metrics["available"], 210)
            control = h.buffer
            h.raise_shade(0, -46, 3.0)
            h.finish_raise(False)
            self.assertEqual(h.buffer, control)
            h.raise_shade(0, -150, 4.0)
            h.finish_raise(True)
            self.assertFalse(h.ui.settings)
            self.assertEqual(h.buffer, original)
            self.assertEqual(h.visible_buffer[:TOP], h.pet_header)

    def test_preview_uses_rgb_without_mutating_rgba_client_input(self):
        h = self.h
        h.Image = motion.Image
        h.buffer = b"\x0a\x20\xf8\x17" * (640 * 480)
        h.format = b"Q"
        ref = h.buffer
        for lib in (None, native_blit):
            h.blitter = lib
            rgb = h.rgb_frame()
            self.assertEqual(rgb, b"\x0a\x20\xf8" * (640 * 480))
            h.scanout(b"R", rgb, h.buffer, h.format)
            self.assertIs(h.buffer, ref)
            self.assertEqual(h.format, b"Q")

    def test_return_frame_keeps_pet_and_clean_lens_surface_separate(self):
        h = self.h
        h.Image = motion.Image
        h.blitter = native_blit if native_blit.available() else None
        last = b"\x15\x11\x01" * (640 * 480)
        with patch.object(pacing, "timeline", return_value=[0.17, 0.6, 0.93]):
            h.return_page(last, None, 0.1)
        self.assertEqual(h.buffer, h.home_image.tobytes())
        self.assertEqual(h.visible_buffer[:TOP], h.pet_header)

    def test_in_app_shade_resumes_at_dragged_rows(self):
        h = self.h
        h.ui.settings = True
        h.ui.warm_shade(h.apps)
        src = b"\x15\x11\x01" * (640 * 480)
        with (
            patch.object(pacing, "timeline", return_value=[0.0, 0.5, 1.0]),
            patch.object(h, "scanout", wraps=h.scanout) as render,
        ):
            h.return_page(src, None, shade=True, rows=183)
        first = render.call_args_list[0].args[1]
        self.assertEqual(first[183 * 1920 :], src[183 * 1920 :])
        self.assertEqual(first[: 183 * 1920], h.buffer[-183 * 1920 :])
        self.assertIsNone(h.visible_buffer)
        self.assertEqual(render.call_args_list[-1].args[1], h.buffer)
        self.assertNotEqual(h.buffer, src)

    def test_main_cadence_stays_close_to_panel(self):
        period = 1 / 59.27
        due = 0
        stamps = []
        for i in range(84):
            now = 1 + i * 0.012
            if now + 0.001 >= due:
                stamps.append(now)
                due = pacing.frame_due(due, now, period)
        self.assertTrue(56 <= len(stamps) <= 61)
        self.assertAlmostEqual(pacing.frame_due(due, 8, period), 8 + period)


if __name__ == "__main__":
    unittest.main()
