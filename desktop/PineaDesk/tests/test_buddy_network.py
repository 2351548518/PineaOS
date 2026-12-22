"""Offline companion worker error protocol and delayed stdout delivery."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import test_video as video
import buddy_io as io


class VoiceNetwork(unittest.TestCase):
    def worker(self):
        worker = io.Voice.__new__(io.Voice)
        worker.proc = Mock()
        worker.proc.poll.return_value = None
        worker.video = Mock()
        worker.until, worker.tail, worker.status = 999, b"", "connecting"
        return worker

    def test_worker_terminal_codes_are_explicit_and_filtered(self):
        for code in io.VOICE_ERRORS:
            worker = self.worker()
            worker.proc.poll.return_value = 1
            with patch.object(io.os, "read", return_value=(code + "\n").encode()):
                self.assertEqual(worker.poll(100), code)
        with patch.object(io.os, "read", return_value=b"voice_other\n"):
            self.assertEqual(self.worker().poll(100), "error")

    def test_delayed_terminal_state_after_video_socket_closed(self):
        worker = self.worker()
        worker.video.send.side_effect = BrokenPipeError()
        with patch.object(io.time, "monotonic", return_value=100):
            worker.submit(b"Jframe")
            worker.submit(b"Jframe")
        worker.video.send.assert_called_once()
        with patch.object(io.os, "read", side_effect=[BlockingIOError(), b"voice_time", b"out\n"]):
            self.assertEqual(worker.poll(100.1), "connecting")
            self.assertEqual(worker.poll(100.2), "connecting")
            worker.proc.poll.return_value = 1
            self.assertEqual(worker.poll(100.3), "voice_timeout")

    def test_closed_socket_never_blocks_desktop(self):
        worker = self.worker()
        worker.video.send.side_effect = ConnectionResetError()
        with (
            patch.object(io.time, "monotonic", return_value=100),
            patch.object(io.os, "read", side_effect=BlockingIOError()),
        ):
            worker.submit(b"Jframe")
            self.assertEqual(worker.poll(100.41), "service_error")

    def test_network_state_never_replaces_service_or_device_error(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(io, "NETWORK", Path(folder)),
            patch.object(io.time, "time", return_value=101),
            patch.object(io.socket, "socket", side_effect=OSError()) as probe,
        ):
            path = Path(folder) / "status"
            path.write_bytes(b"state=gateway\nupdated=90\n")
            for code in (
                "voice_device",
                "voice_cert",
                "voice_queue",
                "voice_auth",
                "voice_dropped",
            ):
                self.assertEqual(io.voice_notice(code), io.VOICE_ERRORS[code])
            probe.assert_not_called()
            self.assertIn("网关", io.voice_notice("voice_timeout"))
            path.write_bytes(b"state=gateway\nupdated=10\n")
            self.assertIn("超时", io.voice_notice("voice_timeout"))

    def test_last_failure_is_read_before_monitor_goes_back_to_checking(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(io, "NETWORK", Path(folder)),
            patch.object(io.time, "time", return_value=101),
            patch.object(io.socket, "socket") as probe,
            patch.object(io.socket, "AF_UNIX", 1, create=True),
        ):
            path = Path(folder) / "status"
            path.write_bytes(b"state=gateway\nupdated=90\n")
            client = probe.return_value.__enter__.return_value
            client.sendto.side_effect = lambda *_: path.write_bytes(
                b"state=checking\nupdated=101\n"
            )
            self.assertIn("网关", io.voice_notice("voice_network"))
            client.setblocking.assert_called_once_with(False)
            client.sendto.assert_called_once_with(b"check", str(Path(folder) / "check.sock"))

    def test_desktop_reports_actual_failure_and_closes_worker(self):
        e = video.DesktopVideo()
        self.addCleanup(e.doCleanups)
        e.setUp()
        e.worker.take_pose.return_value = ""
        e.start()
        e.worker.poll.return_value = "voice_auth"
        e.f.step(0.1)
        self.assertEqual(e.b.sheet, "note")
        self.assertIn("鉴权", e.b.notice)
        e.worker.close.assert_called_once()
        self.assertEqual(e.b.live_until, 0)
