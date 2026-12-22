"""Pure synthetic Maix scanner tests. No hardware, sockets, serial ports or files."""

import contextlib
import io
from pathlib import Path
import struct
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from qr_adapter import QrAdapter


def code(text):
    return NS(
        x=lambda: 10,
        y=lambda: 8,
        w=lambda: 24,
        h=lambda: 16,
        cx=lambda: 22,
        cy=lambda: 16,
        payload=lambda: text,
        corners=lambda: [(10, 8), (34, 8), (34, 24), (10, 24)],
        id=lambda: 123,
        family=lambda: 4,
    )


class QrTests(unittest.TestCase):
    def setUp(self):
        self.cam = Mock()
        self.frame = Mock()
        self.cam.read.return_value = self.frame
        self.small = self.frame.resize.return_value
        self.small.find_qrcodes.return_value = [code("https://example.invalid/秘密")]
        self.small.find_apriltags.return_value = [code(None)]
        self.frame.find_barcodes.return_value = [code("12345")]
        self.port = Mock()
        self.port.report.return_value = 0
        self.comm = NS(CommProtocol=Mock(return_value=self.port))
        self.camera = NS(Camera=Mock(return_value=self.cam))
        self.method = Mock(return_value="UART")
        sdk = NS(
            camera=self.camera,
            comm=self.comm,
            app=NS(get_sys_config_kv=self.method),
            image=NS(Format=NS(FMT_RGB888=1), ApriltagFamilies=NS(TAG36H11=4)),
        )
        block = patch.dict(sys.modules, {"maix": sdk})
        block.start()
        self.addCleanup(block.stop)
        self.ad = QrAdapter()
        self.addCleanup(self.ad.close)

    def begin(self, mode="qr"):
        self.assertEqual(self.ad.request("qr_start", mode), ("qr_state", "on"))
        name, rows = self.ad.read()
        self.assertEqual(name, "frame")
        return rows

    def lock(self, value="1 0"):
        self.assertEqual(self.ad.request("qr_lock", value), ("qr_state", "locked"))
        self.assertIsNone(self.ad.media("@camera", 400, 300))
        self.assertIsNone(self.ad.read())

    def test_start_opt_in_preview_no_text_no_report(self):
        self.assertIsNone(self.ad.read())
        self.assertEqual(self.ad.request("qr_mode", "qr"), ("qr_state", "error"))
        self.camera.Camera.assert_not_called()
        rows = self.begin()
        self.assertEqual(rows.splitlines()[0], "qr 1")
        self.assertNotIn("example", rows)
        self.assertNotIn("秘密", rows)
        self.assertTrue(rows.endswith("20 16 68 16 68 48 20 48"))
        self.frame.resize.assert_called_once_with(320, 240)
        self.small.to_bytes.return_value = bytes(400 * 300 * 3)
        self.assertEqual(self.ad.media("@camera", 400, 300)[:2], (400, 300))
        self.assertIsNone(self.ad.media("not-a-file", 60, 50))
        self.assertIsNone(self.ad.media("@camera", 999, 300))
        self.assertEqual(self.ad.request("qr_view", "1 0"), ("qr_state", "stale"))
        self.comm.CommProtocol.assert_not_called()
        self.method.assert_not_called()

    def test_continuous_once_per_code_and_no_repeat_after_lock(self):
        self.small.find_qrcodes.return_value = [code("A"), code("A"), code("B"), code("bad\n")]
        self.assertEqual(self.ad.request("qr_stream", "qr"), ("qr_state", "on"))
        self.ad.read()
        self.ad.read()
        self.assertEqual([c.args for c in self.port.report.call_args_list], [(6, b"A"), (6, b"B")])
        self.lock("2 0")
        self.assertFalse(self.ad._until)
        self.assertFalse(self.ad._seen)
        self.assertEqual(self.ad.request("qr_view", "2 0"), ("qr_text", "0\nA"))
        self.assertEqual(self.ad.request("qr_confirm_uart", "2 0"), ("qr_sent", "blocked"))

    def test_stream_switch_pause_and_resume_require_new_consent(self):
        self.ad.request("qr_stream", "bar")
        self.ad.read()
        self.assertEqual(self.port.report.call_count, 1)
        self.ad.request("qr_mode", "tag")
        self.ad.read()
        self.assertFalse(self.ad._until)
        self.ad.request("qr_stop", "")
        self.assertIsNone(self.ad.read())
        self.begin()
        self.port.report.assert_called_once_with(5, b"12345")

    def test_stream_tag_motion_dedup_and_clock_expiry(self):
        self.ad.request("qr_stream", "tag")
        self.ad.read()
        moving = code(None)
        moving.x = lambda: 45
        self.small.find_apriltags.return_value = [moving]
        self.ad.read()
        self.port.report.assert_called_once()
        with patch("qr_adapter.time.monotonic", return_value=self.ad._until):
            self.assertEqual(self.ad.read(), ("qr_state", "uart_off"))
        self.assertIsNone(self.ad._camera)

    def test_stream_fails_closed_on_driver_and_channel_changes(self):
        self.method.return_value = "tcp"
        self.assertEqual(self.ad.request("qr_stream", "qr"), ("qr_state", "uart_off"))
        self.camera.Camera.assert_not_called()
        self.method.return_value = "uart"
        self.ad.request("qr_stream", "qr")
        self.method.return_value = "tcp"
        self.assertEqual(self.ad.read(), ("qr_state", "uart_off"))
        self.port.report.assert_not_called()
        self.method.return_value = "uart"
        self.ad.request("qr_stream", "qr")
        self.port.report.side_effect = RuntimeError()
        self.assertEqual(self.ad.read(), ("qr_state", "uart_off"))
        self.assertIsNone(self.ad.read())
        self.port.report.assert_called_once()
        self.assertFalse(self.ad._seen)

    def test_qr_requires_current_frame_explicit_view_and_one_report(self):
        self.begin()
        self.ad.read()
        self.assertEqual(self.ad.request("qr_lock", "1 0"), ("qr_state", "stale"))
        self.lock("2 0")
        self.cam.close.assert_called_once()
        self.assertEqual(self.ad.request("qr_confirm_uart", "2 0"), ("qr_sent", "blocked"))
        self.assertEqual(
            self.ad.request("qr_view", "2 0"), ("qr_text", "1\nhttps://example.invalid/秘密")
        )
        self.ad.request("qr_hide", "")
        self.assertEqual(self.ad.request("qr_confirm_uart", "2 0"), ("qr_sent", "blocked"))
        self.ad.request("qr_view", "2 0")
        self.comm.CommProtocol.assert_not_called()
        self.assertEqual(self.ad.request("qr_confirm_uart", "2 0"), ("qr_sent", "ok"))
        self.assertEqual(self.ad.request("qr_confirm_uart", "2 0"), ("qr_sent", "blocked"))
        self.port.report.assert_called_once_with(6, "https://example.invalid/秘密".encode())
        self.port.close.assert_called_once()
        self.ad.close()
        self.assertEqual(self.ad._hits, [])
        self.assertIsNone(self.ad._revealed)
        self.cam.close.assert_called_once()

    def test_barcode_roi_and_mode_switch(self):
        self.begin()
        self.assertEqual(self.ad.request("qr_mode", "bar"), ("qr_state", "on"))
        self.assertEqual(self.ad.read()[1], "bar 2\n5 10 8 34 8 34 24 10 24")
        self.frame.find_barcodes.assert_called_once_with([107, 171, 426, 137])
        self.camera.Camera.assert_called_once()
        self.lock("2 0")
        self.ad.request("qr_view", "2 0")
        self.ad.request("qr_confirm_uart", "2 0")
        self.port.report.assert_called_once_with(5, b"12345")

    def test_april_tag_protocol(self):
        rows = self.begin("tag")
        self.assertEqual(rows, "tag 1\n11 40 32 136 32 136 96 40 96")
        self.frame.resize.assert_called_once_with(160, 120)
        self.small.find_apriltags.assert_called_once_with([1, 1, 159, 119], 4)
        self.lock()
        text = self.ad.request("qr_view", "1 0")[1]
        self.assertIn("ID 123", text)
        self.assertIn("(88, 64)", text)
        self.ad.request("qr_confirm_uart", "1 0")
        self.port.report.assert_called_once_with(7, struct.pack("<BHHHHH", 4, 123, 40, 32, 96, 64))

    def test_never_send_to_network_or_other_channel(self):
        self.method.return_value = "tcp"
        self.begin()
        self.lock()
        self.assertTrue(self.ad.request("qr_view", "1 0")[1].startswith("0\n"))
        self.assertEqual(self.ad.request("qr_confirm_uart", "1 0"), ("qr_sent", "blocked"))
        self.comm.CommProtocol.assert_not_called()

    def test_recheck_policy_and_reject_payload_injection(self):
        self.begin()
        self.lock()
        self.ad.request("qr_view", "1 0")
        self.method.return_value = "unknown"
        self.assertEqual(self.ad.request("qr_confirm_uart", "1 0"), ("qr_sent", "blocked"))
        self.assertEqual(self.ad.request("qr_confirm_uart", "1 0\npayload"), ("qr_state", "stale"))
        self.comm.CommProtocol.assert_not_called()

    def test_binary_and_control_characters_never_sent(self):
        self.small.find_qrcodes.return_value = [code(b"\xff\x00"), code("A\nB"), code("x" * 4097)]
        self.assertEqual(len(self.begin().splitlines()), 3)
        self.lock()
        for ref in ("1 0", "1 1"):
            text = self.ad.request("qr_view", ref)[1]
            self.assertTrue(text.startswith("0\n"))
            self.assertTrue(text[2:].isprintable())
            self.assertEqual(self.ad.request("qr_confirm_uart", ref), ("qr_sent", "blocked"))
        self.comm.CommProtocol.assert_not_called()

    def test_limit_and_no_logging_on_failure(self):
        self.small.find_qrcodes.return_value = [code("sample")] * 22
        self.assertEqual(len(self.begin().splitlines()), 9)
        self.small.find_qrcodes.side_effect = ValueError("must not appear")
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            self.assertEqual(self.ad.read(), ("qr_state", "error"))
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(self.ad._hits, [])
        self.assertIsNone(self.ad.read())
        self.cam.close.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
