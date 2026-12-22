"""Regression of shade failure recovery and delayed companion heartbeats."""

import sys, unittest
from unittest.mock import Mock, patch
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import buddy_io, main, session, shade


class Recovery(unittest.TestCase):
    def setUp(self):
        h = self.h = main.Host.__new__(main.Host)
        h.ui = Mock()
        h.present_fixed = Mock()
        h.image = Mock()
        h.image.from_bytes.return_value = "new"
        h.ui.transition.return_value.tobytes.return_value = b"error"
        self.item = {"id": "settings", "name": "Settings"}
        h.controls = shade.Sheet(h, Mock(), NS(state=[0] * 8))
        h.controls.bind(self.item, "system")
        h.controls.visible = True
        h.controls.rows = 480
        h.panel_frame = b"obsolete"

    def test_warning_takes_over_software_sheet(self):
        self.warning()

    def test_warning_releases_overlay_before_paint(self):
        h = self.h
        h.graphics = Mock(rows=480)

        def check(_):
            h.graphics.clear.assert_called_once()

        h.present_fixed.side_effect = check
        self.warning()

    def warning(self):
        h = self.h
        with patch.object(main, "update_status") as notify:
            h.warning(self.item)
        h.present_fixed.assert_called_once_with("new")
        notify.assert_called_once_with("error")
        self.assertTrue(h.error)
        self.assertFalse(h.controls.visible)
        self.assertIsNone(h.panel_frame)
        self.assertEqual(h.buffer, b"error")

    def test_fallback_restores_system_owner_after_failed_sdk_cleanup(self):
        def fail(host, *unused):
            host.controls.bind()
            raise OSError("simulated")

        def fallback(host, *unused):
            self.assertEqual(host.controls.origin, "system settings")
            self.assertEqual(host.controls.label, "shade settings")
            self.assertEqual(host.controls.source, "Settings")
            return "ok"

        sdk = NS(visit=fail)
        old = list(sys.path)
        try:
            with (
                patch.dict(sys.modules, {"pinea_runtime": sdk, "system_pages": NS(visit=fallback)}),
                patch.object(session, "sdk_ready", return_value=True),
            ):
                self.assertEqual(main.visit_system(self.h, self.item), "ok")
        finally:
            sys.path[:] = old


class Sensor(unittest.TestCase):
    def sensor(self, packets):
        c = buddy_io.Camera.__new__(buddy_io.Camera)
        c.sock = Mock()
        c.sock.recv.side_effect = packets
        c.proc = NS(poll=lambda: None)
        c.ready = True
        c.timeout = 7
        return c

    def test_late_backlog_does_not_emit_stale_actions(self):
        c = self.sensor([b"alive", b"Hwave"] + [b"wave"] * 8 + [BlockingIOError(), b"palm"])
        self.assertIsNone(c.poll(7.1))
        self.assertTrue(c.draining)
        self.assertIsNone(c.poll(7.2))
        self.assertFalse(c.draining)
        self.assertFalse(c.hand)
        self.assertEqual(c.poll(7.3), "palm")

    def test_expired_heartbeat_without_data_errors(self):
        with self.assertRaisesRegex(OSError, "timeout"):
            self.sensor([BlockingIOError()]).poll(8)

    def test_late_error_is_not_ignored(self):
        for packet in (b"", b"error"):
            with self.assertRaisesRegex(OSError, "stopped"):
                self.sensor([b"alive", packet]).poll(8)


if __name__ == "__main__":
    unittest.main()
