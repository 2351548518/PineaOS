"""Offline simulated camera and Maix image tests; config files stay inside TemporaryDirectory."""

import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE.parents[1] / "frameworks/PineaSDK/app"))
spec = importlib.util.spec_from_file_location("find_blobs_bridge", BASE / "app/color_adapter.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class ColorTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Path(td.name).resolve() / "app" / "lab.txt"
        self.capture = Mock()
        self.picture = Mock()
        self.capture.read.return_value = self.picture
        self.sdk = NS(
            camera=NS(Camera=Mock(return_value=self.capture)),
            image=NS(Format=NS(FMT_RGB888=1), Fit=NS(FIT_FILL=2)),
        )
        module = patch.dict(sys.modules, {"maix": self.sdk})
        module.start()
        self.addCleanup(module.stop)
        self.driver = bridge.ColorAdapter(self.store)
        self.addCleanup(self.driver.close)
        self.target = NS(
            rect=lambda: [12, 18, 84, 48], cx=lambda: 54, cy=lambda: 42, pixels=lambda: 2048
        )
        self.find = self.picture.find_blobs
        self.find.return_value = [self.target]
        self.picture.get_pixel.return_value = [250, 3, 1]
        self.picture.get_statistics.return_value = NS(
            l_mean=lambda: 52, a_mean=lambda: 81, b_mean=lambda: 67
        )

    def start(self):
        self.assertEqual(self.driver.request("color_open", "")[0], "color")

    def test_open_live_pause_recompute_and_close(self):
        self.assertIsNone(self.driver.read())
        self.start()
        self.sdk.camera.Camera.assert_called_once_with(320, 240, 1)
        self.assertEqual(self.driver.read(), ("frame", "12 18 84 48 54 42 2048"))
        self.assertEqual(self.find.call_args.args[0], [list(bridge.DEFAULT)])
        self.assertIs(self.driver._frame, self.picture)
        self.driver.request("freeze", "1")
        self.assertIsNone(self.driver.read())
        change = self.driver.request("color_set", "1 20 80 -40 50 -10 70")
        self.assertEqual(change, ("color_preview", "12 18 84 48 54 42 2048"))
        self.picture.binary.assert_called_once_with([[20, 80, -40, 50, -10, 70]], copy=True)
        self.assertIs(self.driver._frame, self.picture.binary.return_value)
        self.assertEqual(
            self.driver.request("color_pick", "160 120"), ("color_pixel", "250 3 1 52 81 67")
        )
        self.picture.get_pixel.assert_called_once_with(160, 120, True)
        self.capture.read.assert_called_once()
        self.driver.request("freeze", "0")
        self.assertEqual(self.driver.read()[0], "frame")
        self.driver.close()
        self.driver.close()
        self.capture.close.assert_called_once()
        self.assertIsNone(self.driver.read())
        self.assertIsNone(self.driver.media("@camera", 384, 288))
        self.assertFalse(self.store.exists())

    def test_invalid_limits_and_persistence(self):
        self.start()
        for bad in (
            "",
            "0 36 35 20 20 3 4",
            "2 10 55 33 50 30 40",
            "0 0 101 0 0 0 0",
            "0 0 100 -129 127 0 0",
            "1 0 100 -128 127 20 130",
            "1 0 1 0 1 not data",
        ):
            self.assertEqual(self.driver.request("color_set", bad), ("color_note", "invalid"))
        self.assertEqual(self.driver.values, bridge.DEFAULT)
        self.assertEqual(self.driver.request("color_pick", "320 451"), ("color_note", "pixel"))
        self.driver.request("color_set", "1 12 40 -34 120 -20 19")
        self.assertFalse(self.store.exists())
        self.assertEqual(self.driver.request("color_save", ""), ("color_note", "saved"))
        self.driver.close()
        self.assertEqual(self.driver.request("color_open", ""), ("color", "12 40 -34 120 -20 19"))
        self.assertFalse(self.driver.binary)
        self.store.write_bytes(b"partial")
        self.start()
        self.assertEqual(self.driver.values, bridge.DEFAULT)

    def test_bound_rows_privacy_and_recovery(self):
        self.start()
        self.find.return_value = [self.target] * 90
        self.assertLessEqual(len(self.driver.read()[1].splitlines()), 12)
        self.find.side_effect = RuntimeError("sensitive")
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs), contextlib.redirect_stderr(logs):
            self.assertEqual(self.driver.read(), ("color", "error"))
        self.assertEqual(logs.getvalue(), "")
        self.assertIsNone(self.driver._frame)
        self.assertIsNone(self.driver._source)
        self.capture.close.assert_called_once()
        self.find.side_effect = None
        self.start()
        self.assertIsNone(self.driver.error)

    def mock_uart(self):
        self.sdk.app = NS(get_sys_config_kv=Mock(return_value="uart"))
        self.sdk.comm = NS(CommProtocol=Mock())
        self.port = self.sdk.comm.CommProtocol.return_value
        self.port.report.return_value = 0
        self.target.mini_corners = lambda: [(238, 55), (277, -9), (334, 25), (295, 90)]
        self.start()

    def test_uart_opt_in_payload_rate_pause_and_cleanup(self):
        self.mock_uart()
        self.driver.read()
        self.sdk.comm.CommProtocol.assert_not_called()
        self.assertEqual(self.driver.request("color_uart", "on"), ("color_uart", "on"))
        with patch.object(bridge.time, "monotonic", return_value=3.0):
            self.driver.read()
            self.driver.read()
        expected = bytes.fromhex("EE 00 37 00 15 01 F7 FF 4E 01 19 00 27 01 5A 00")
        self.port.report.assert_called_once_with(0x08, expected)
        self.driver.request("freeze", "1")
        self.port.close.assert_called_once()
        self.assertEqual(self.driver.request("color_uart", "on"), ("color_uart", "disabled"))
        self.driver.request("freeze", "0")
        self.driver.read()
        self.port.report.assert_called_once()
        self.driver.request("color_uart", "on")
        self.driver.close()
        self.assertEqual(self.port.close.call_count, 2)

    def test_uart_disabled_missing_geometry_and_transport_errors(self):
        self.mock_uart()
        self.sdk.app.get_sys_config_kv.return_value = "none"
        self.assertEqual(self.driver.request("color_uart", "on"), ("color_uart", "disabled"))
        self.sdk.comm.CommProtocol.assert_not_called()
        self.sdk.app.get_sys_config_kv.return_value = "uart"
        self.driver.request("color_uart", "on")
        del self.target.mini_corners
        self.assertEqual(self.driver.read(), ("color_uart", "corners"))
        self.port.report.assert_not_called()
        self.port.close.assert_called_once()
        self.target.min_corners = lambda: [1, 2, 3, 4, 5, 6, 7, 8]
        self.driver.request("color_uart", "on")
        self.port.report.return_value = 1
        self.assertEqual(self.driver.read(), ("color_uart", "error"))
        self.port.report.assert_called_once_with(
            0x08, bytes.fromhex("01000200030004000500060007000800")
        )
        self.assertEqual(self.port.close.call_count, 2)
        self.assertEqual(self.driver.read()[0], "frame")
        self.port.report.assert_called_once()

    def test_hard_link_is_never_replaced(self):
        self.start()
        self.store.parent.mkdir()
        other = self.store.with_name("unrelated")
        other.write_bytes(b"untouched")
        try:
            self.store.hardlink_to(other)
        except OSError:
            self.skipTest("hardlinks unavailable")
        self.assertEqual(self.driver.request("color_save", ""), ("color_note", "save_error"))
        self.assertEqual(other.read_bytes(), b"untouched")


if __name__ == "__main__":
    unittest.main(verbosity=2)
