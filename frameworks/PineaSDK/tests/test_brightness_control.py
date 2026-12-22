"""Settings resume contract. Synthetic touch, native replies and backlight."""

from collections import deque
import ctypes as C
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pinea_runtime as rt


class Replies:
    """The Settings ABI actions used by Display, Back and the shade shortcut."""

    def __init__(self):
        self.answers = []

    def pd_start(self, name, size):
        return 1

    def pd_close(self, handle):
        pass

    def pd_event(self, handle, op, x, y, dx, dy, now, data, size, out):
        reply = b""
        if op == 5:
            self.answers.append(data)
            reply = b"redraw"
        elif op == 4 or (op == 1 and x == 42):
            reply = b"redraw"
        elif op == 1:
            reply = {
                (505, 122): b"request\nbrightness\nread",
                (320, 300): b"request\nbrightness\n60",
                (535, 50): b"request\nshade\n",
                (95, 122): b"request\nsettings\ninfo",
            }.get((x, y), b"")
        self.raw = C.create_string_buffer(reply)
        C.cast(out, C.POINTER(rt.P))[0] = C.addressof(self.raw)
        return len(reply)


class Brightness(unittest.TestCase):
    def setUp(self):
        self.lib = Replies()
        self.level = 50.0
        self.screen = NS(
            get_backlight=Mock(side_effect=lambda: self.level),
            set_backlight=Mock(side_effect=lambda n: setattr(self, "level", n)),
        )
        self.adapter = NS(request=Mock(return_value=("settings", "test")))
        for key, obj in (("_lib", self.lib), ("_driver", self.adapter)):
            stub = patch.object(rt, key, return_value=obj)
            stub.start()
            self.addCleanup(stub.stop)

    def test_back_and_back_button_stop_tracking_the_display(self):
        for back in ((4,), (1, 42, 50)):
            with self.subTest(back=back), rt.Application("settings", self.screen) as p:
                p.event(1, 505, 122)
                p.event(*back)
                before = self.screen.get_backlight.call_count
                p._resume_display()
                p.event(1, 95, 122)
                p._resume_display()
                self.assertEqual(self.screen.get_backlight.call_count, before)
                self.assertEqual(self.lib.answers[-1], b"settings\ntest")

    def test_refresh_uses_last_confirmed_level_and_does_not_write(self):
        with rt.Application("settings", self.screen) as p:
            p.event(1, 505, 122)
            p.event(1, 320, 300)
            self.level = 60.1
            p.dirty = False
            p._resume_display()
            self.assertFalse(p.dirty)
            self.level = 77.0
            p._resume_display()
            self.assertTrue(p.dirty)
            self.assertEqual(
                self.lib.answers, [b"brightness\n50", b"brightness\n60", b"brightness\n77"]
            )
            self.screen.set_backlight.assert_called_once_with(60.0)

    def test_missing_display_is_nonfatal_and_can_recover(self):
        with rt.Application("settings", None) as p:
            p.event(1, 505, 122)
            p._resume_display()
            p.screen = self.screen
            p._resume_display()
            self.assertEqual(self.lib.answers, [b"brightness\nerror", b"brightness\n50"])

    def visit(self, name="settings", *, shortcut=False, changed=True):
        idle = (0, 0, False)
        rows = deque([idle, (505 if name == "settings" else 250, 122, True), idle, *([idle] * 12)])
        rows.extend([(535, 50, True), idle] if shortcut else [(320, 7, True), idle])
        rows.extend([idle] * 10 + [(306, 469, True), idle] + [idle] * 14)
        panel = NS(
            notified=False, moving=False, busy=False, prime=Mock(), bind=Mock(), back=lambda: False
        )

        def show():
            panel.notified = panel.busy = True

        def contact(x, y, down):
            if down and y == 7:
                show()
            elif panel.notified and down and y == 469:
                if changed:
                    self.level = 85.0
                panel.notified = panel.busy = False
                return True
            return panel.notified

        def frame(page):
            page.dirty = False
            return bytes(640 * 480 * 3)

        panel.input, panel.open = contact, show
        h = NS(
            controls=panel,
            ending=False,
            screen=self.screen,
            touch=NS(read=rows.popleft),
            app=NS(need_exit=lambda: not rows, set_exit_flag=Mock()),
            reveal_page=Mock(),
            bar=None,
            tile_center=Mock(),
            activity_tick=Mock(),
            standby=NS(maintain=Mock()),
            buffer=None,
            output=Mock(),
            ui=NS(),
            return_page=Mock(),
            wait_desktop=Mock(),
        )
        stubs = {
            "native_return": NS(NEXT=NS(exists=lambda: False)),
            "navigation": NS(edge=None),
            "PIL": NS(Image=NS(frombytes=Mock())),
        }
        with patch.dict(sys.modules, stubs), patch.object(rt.Application, "frame", frame):
            rt.visit(h, Mock(), {"id": name})
        self.assertFalse(rows)
        self.screen.set_backlight.assert_not_called()
        return h.output.call_count

    def test_pull_updates_display_exactly_once_after_dismissal(self):
        self.assertEqual(self.visit(), 2)
        self.assertEqual(self.screen.get_backlight.call_count, 2)
        self.assertEqual(self.lib.answers, [b"brightness\n50", b"brightness\n85"])

    def test_settings_shortcut_retains_display_binding(self):
        self.visit(shortcut=True)
        self.assertEqual(self.screen.get_backlight.call_count, 2)
        self.assertEqual(self.lib.answers, [b"brightness\n50", b"brightness\n85"])

    def test_unchanged_reading_does_not_redraw(self):
        self.assertEqual(self.visit(changed=False), 1)
        self.assertEqual(self.screen.get_backlight.call_count, 2)
        self.assertEqual(self.lib.answers, [b"brightness\n50"])

    def test_gallery_never_probes_brightness(self):
        self.visit("photos")
        self.screen.get_backlight.assert_not_called()


if __name__ == "__main__":
    unittest.main()
