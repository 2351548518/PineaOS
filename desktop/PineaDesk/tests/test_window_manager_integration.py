"""Exercise the Python WM and real Host/Sheet with a memory-only display.

Default discovery uses ctypes callbacks. On a trusted build, use
python3 -IBu tests/test_window_manager_integration.py --lib native/libdisplay24.so
to repeat the same tests through the actual C ABI. We never call the native
heartbeat or the framebuffer entry points from this process.
"""

import ctypes as C
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import main, shade, shell_core

LIB = None


class Policy:
    """Minimal fake backend; start above 32 bits to exercise token width."""

    def __init__(self):
        self.token = 2**36
        self.pinea_wm_bind = C.CFUNCTYPE(C.c_uint64, C.c_int)(self.bind)
        self.pinea_wm_frame = C.CFUNCTYPE(C.c_int, C.c_uint64)(self.frame)
        self.pinea_wm_panel = C.CFUNCTYPE(C.c_int, C.c_uint64, C.c_int, C.c_int)(self.panel)
        self.pinea_wm_pulse = C.CFUNCTYPE(None)(lambda: None)

    def bind(self, kind):
        self.token += 1
        self.hidden = self.stale = False
        return self.token

    def frame(self, token):
        if token != self.token:
            return -1
        self.stale = self.hidden
        return int(not self.hidden)

    def panel(self, token, rows, hw):
        if token != self.token:
            return -1
        self.hidden = rows == 480 or (rows > 0 and not hw)
        if rows and not hw:
            self.stale = True
        if self.stale and not self.hidden:
            self.stale = False
            return 1
        return 0


class Integration(unittest.TestCase):
    def setUp(self):
        h = self.h = main.Host.__new__(main.Host)
        h.wm = shell_core.WindowManager(LIB if LIB is not None else Policy())
        self.events = []
        self.status = []
        self.reject = False
        h.screen = NS(show=lambda pixels: self.events.append(("base", pixels)))
        h.image = NS(
            Format=NS(FMT_RGB888=1, FMT_RGBA8888=2),
            from_bytes=lambda w, height, fmt, raw, copy: raw,
        )

        def show(data, length, rows, redraw):
            self.events.append(("show", rows))
            return int(not self.reject)

        display = NS(
            pinea_window_show=show,
            pinea_window_clear=lambda: self.events.append(("clear",)),
            pinea_display_idle=lambda value: None,
        )
        state = Mock()
        state.__truediv__ = Mock(return_value=NS(exists=lambda: False))
        h.graphics = shell_core.Graphics(display, state)
        self.window = NS(state=[0] * 13, compose=lambda base, panel, n: b"mix:" + base)
        h.controls = self.sheet = shade.Sheet(h, self.status.append, self.window)
        self.item = dict(id="camera", name="Camera")
        self.sheet.bind(self.item)
        self.client = self.sheet.token
        self.pixels = bytes(640 * 480 * 3)
        h.output(b"R", b"initial", owner=self.client)
        self.events.clear()

    def panel(self, height):
        s = self.sheet
        s.visible, s.pixels, s.rows = True, self.pixels, height
        s.present(height)

    def test_abi_and_owner_changes_do_not_accept_late_frames(self):
        wm = self.h.wm
        self.assertIs(wm.bind.restype, C.c_uint64)
        self.assertEqual(wm.frame.argtypes[0], C.c_uint64)
        self.assertEqual(wm.panel.argtypes[0], C.c_uint64)
        self.assertIsNone(wm.pulse.restype)
        if LIB is None:
            self.assertGreater(self.client, 2**32)
        self.panel(480)
        self.h.output(b"R", b"old", owner=self.client)
        self.sheet.bind(self.item)
        self.assertNotEqual(self.client, self.sheet.token)
        self.h.output(b"R", b"reopened", owner=self.sheet.token)
        self.h.output(b"R", b"stale", owner=self.client)
        self.assertEqual(wm.panel(self.client, 480, 1), -1)
        self.assertEqual(self.h.buffer, b"reopened")
        self.assertEqual(self.events, [("show", 480), ("clear",), ("base", b"reopened")])

    def test_first_uncovered_row_already_has_latest_static_frame(self):
        self.panel(480)
        self.sheet.finish()
        for i in range(30):
            self.h.output(b"R", bytes([i]), owner=self.client)
        self.assertEqual(self.events, [("show", 480)])
        self.panel(479)
        self.panel(470)
        self.assertEqual(self.events[1:], [("base", bytes([29])), ("show", 479), ("show", 470)])
        self.h.output(b"R", b"live", owner=self.client)
        self.assertEqual(self.events[-1], ("base", b"live"))
        self.sheet.rows = 0
        self.sheet.finish()
        self.assertEqual(self.h.buffer, b"live")
        self.assertEqual(self.status, ["shade camera", "active camera"])

    def test_software_fallback_cannot_be_overpainted_by_client(self):
        self.panel(480)
        self.h.output(b"R", b"hidden", owner=self.client)
        self.reject = True
        self.panel(173)
        self.assertEqual(self.events[-1], ("base", b"mix:hidden"))
        self.assertFalse(self.h.graphics.plane)
        self.events.clear()
        self.h.output(b"R", b"new", owner=self.client)
        self.assertEqual(self.events, [])
        self.panel(122)
        self.assertEqual(self.events, [("base", b"mix:new")])
        self.panel(0)
        self.h.output(b"R", b"uncovered", owner=self.client)
        self.assertEqual(self.events[-1], ("base", b"uncovered"))

    def test_system_page_reveals_without_waiting_for_a_new_event(self):
        self.sheet.bind(dict(id="settings"), "system")
        self.h.output(b"R", b"system")
        self.panel(480)
        self.h.output(b"R", b"changed")
        self.events.clear()
        self.panel(300)
        self.assertEqual(self.events, [("base", b"changed"), ("show", 300)])

    def test_warning_retires_covered_client_and_pending_replay(self):
        self.panel(480)
        self.h.output(b"R", b"old", owner=self.client)
        self.h.ui = Mock()
        self.h.ui.transition.return_value.tobytes.return_value = b"error"
        with patch.object(main, "update_status"):
            self.h.warning(self.item)
        self.h.output(b"R", b"stale", owner=self.client)
        self.assertEqual(self.events, [("show", 480), ("clear",), ("base", b"error")])
        self.assertFalse(self.sheet.visible)
        self.assertEqual(self.h.buffer, b"error")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--lib":
        LIB = C.CDLL(str(Path(sys.argv[2]).resolve(strict=True)))
        del sys.argv[1:]
    unittest.main()
