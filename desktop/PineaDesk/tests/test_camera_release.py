"""Desktop handoff regression with a real IPC pair and a delayed camera process.

No camera, media files, board or display required.
"""

from pathlib import Path
import socket
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main
import session


class CameraRelease(unittest.TestCase):
    def setUp(self):
        self.h = h = main.Host.__new__(main.Host)
        self.s = s = session.Session("camera")
        s.ready = True
        s.frames = 1
        s.proc = self.proc = Mock()
        self.proc.poll.return_value = None
        self.reaping = Event()
        self.exit = Event()

        def wait(timeout):
            self.reaping.set()
            self.exit.wait(timeout)
            return 0

        self.proc.wait.side_effect = wait
        s.buffer = self.mapping = Mock()
        s.sock, self.peer = socket.socketpair()
        self.peer.settimeout(1.0)
        self.addCleanup(self.shutdown)
        for p in (
            patch.object(main, "NEXT", Mock(exists=lambda: False)),
            patch.object(main, "update_status"),
            patch.object(main, "STATE", MagicMock()),
        ):
            p.start()
            self.addCleanup(p.stop)
        h.current = None
        h.page = 0
        h.apps = []
        h.ending = h.error = h.confirm = h.wait_lift = False
        h.activity_page = h.drag = h.pressed = False
        h.buffer = b"desktop"
        h.format = b"R"
        h.standby = SimpleNamespace(take=lambda key: s, maintain=Mock())
        h.touch = Mock()
        h.touch.read.return_value = (0, 0, False)
        h.app = Mock()
        h.app.need_exit.return_value = False
        h.ui = Mock(settings=False, pages=3, _hits=["tile"])
        h.home_image = h.card = Mock()
        h.calibrate = h.prepare = h.desktop_rgb = h.enter_page = Mock()
        h.home = Mock()
        h.motion = Mock()
        h.paint = Mock()
        h.return_page = Mock()
        h.scanout = Mock()
        h.packed = Mock(return_value=b"desktop")
        h.hosted = Mock()
        h.index = {
            i: dict(id=i, managed=True)
            for i in ("camera", "benchmark", "imu_ahrs", "settings", "minicpm_go")
        }

    def shutdown(self):
        self.exit.set()
        self.peer.close()
        if self.h.camera_release:
            self.h.camera_release.join(2)
        if not self.s.detached:
            self.s.close()

    def retire(self):
        self.s.request_stop()
        with self.s:
            self.h.camera_release = self.s.retire_camera(True)
        self.assertTrue(self.h.camera_busy())

    def test_handoff_while_socket_and_child_remain_live(self):
        h = self.h
        h.app.need_exit.return_value = True
        h._hosted(h.index["camera"])
        h.return_page.assert_called_once()
        self.assertIsNone(h.current)
        self.assertFalse(h.wait_lift, "First new desktop touch must not be discarded")
        self.assertTrue(h.camera_busy())
        self.mapping.close.assert_not_called()
        # A late touch, RGB frame, idle probe and app.need_exit all get
        # terminal responses. No display or input call reaches the host.
        h.touch.read.reset_mock()
        h.scanout.reset_mock()
        for request, reply in (
            (b"T", b"X"),
            (b"A", b"X"),
            (b"R", b"X"),
            (b"Z", b"X"),
            (b"L", b"Y"),
        ):
            self.peer.sendall(request)
            self.assertEqual(self.peer.recv(8), reply)
        h.touch.read.assert_not_called()
        h.scanout.assert_not_called()
        h.choose("@next")
        self.assertEqual(h.page, 1)
        h.home.assert_called_once_with(1)
        with patch.object(main, "verified", return_value=True):
            for key in ("benchmark", "imu_ahrs"):
                h.choose(key)
                h.hosted.assert_called_with(h.index[key])
        self.peer.sendall(b"E")
        self.assertTrue(self.reaping.wait(1))
        self.assertTrue(h.camera_busy(), "E does not release the device until waitpid")
        self.exit.set()
        h.camera_release.join(1)
        self.assertFalse(h.camera_busy())
        self.mapping.close.assert_called_once()
        self.proc.wait.assert_called_once()
        self.proc.terminate.assert_not_called()

    def test_contact_spanning_transition_still_requires_lift(self):
        h = self.h
        h.app.need_exit.return_value = True
        h.touch.read.return_value = (117, 312, True)
        h._hosted(h.index["camera"])
        h.return_page.assert_called_once()
        self.assertTrue(h.wait_lift)
        self.assertTrue(h.camera_busy())

    def test_warm_return_preloads_only_generic_client(self):
        h = self.h
        h.ui.warm = True
        h.app.need_exit.return_value = True
        h._hosted(h.index["camera"])
        self.assertTrue(h.camera_busy())
        h.standby.maintain.assert_called_with(True)
        h.hosted.assert_not_called()
        self.assertFalse(h.wait_lift)
        self.assertIsNone(h.current)

    def test_reopen_waits_before_spawning(self):
        self.retire()
        h = self.h

        def release():
            h.hosted.assert_not_called()
            self.peer.sendall(b"E")
            self.exit.set()
            return (0, 0, False)

        h.touch.read.side_effect = release
        with patch.object(main, "verified", return_value=True):
            h.choose("camera")
        h.hosted.assert_called_once_with(h.index["camera"])
        self.assertFalse(h.camera_busy())
        self.assertTrue(self.reaping.is_set())
        self.assertEqual(h.ui._hits, ["tile"])

    def test_cancel_reopen_keeps_flush_alive(self):
        self.retire()
        h = self.h
        for key, path in (
            ("camera", [(300, 469, 1), (300, 341, 1), (300, 341, 0)]),
            ("settings", [(3, 235, 1), (112, 232, 1), (112, 232, 0)]),
        ):
            h.touch.read.side_effect = path
            with patch.object(main, "verified", return_value=True):
                h.choose(key)
            self.assertTrue(h.camera_busy())
            self.assertTrue(h.wait_lift)
        h.hosted.assert_not_called()
        self.assertEqual(h.home.call_count, 2)
        self.mapping.close.assert_not_called()

    def test_companion_waits_for_exit(self):
        self.retire()
        h = self.h
        h.buddy = Mock(lens_request=False, opened=False)
        h.band = Mock(return_value=None)
        h.companion_tick()
        h.buddy.tick.assert_not_called()
        self.peer.sendall(b"E")
        self.exit.set()
        h.camera_release.join(1)
        h.companion_tick()
        h.buddy.tick.assert_called_once()

    def test_thread_start_failure_retains_synchronous_ownership(self):
        self.exit.set()
        self.s.request_stop()
        with self.s, patch("threading.Thread.start", side_effect=RuntimeError):
            self.assertIsNone(self.s.retire_camera(True))
            self.assertFalse(self.s.detached)
        self.mapping.close.assert_called_once()
        self.proc.wait.assert_called_once()


if __name__ == "__main__":
    unittest.main()
