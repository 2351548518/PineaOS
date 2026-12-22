"""Only a settled page may wait. The same input owner handles every gesture."""

import sys, time, unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main, session
from navigation import EdgeFilter


class WaitTests(unittest.TestCase):
    def test_select_existing_input_and_deadlines(self):
        host = main.Host.__new__(main.Host)
        host.touch_wait_fd = 27
        host.pressed = host.drag = None
        host.buddy = SimpleNamespace(sensor=SimpleNamespace(sock=33), jump=0)
        host.touch = Mock()
        with patch("select.select") as ready, patch.object(main.pacing, "wait_input") as fallback:
            host.wait_desktop(100)
            ready.assert_called_once_with([27, 33], [], [], 0.085)
            host.buddy.jump = time.monotonic() + 20
            host.wait_desktop(100)
            ready.assert_called_with([27, 33], [], [], 0.038)
            host.wait_desktop(30)
            ready.assert_called_with([27, 33], [], [], 0.03)
            ready.side_effect = OSError()
            host.wait_desktop(100)
            fallback.assert_called_with(host.touch, 100)
            self.assertIsNone(host.touch_wait_fd)
            ready.side_effect = None
            host.wait_desktop(100)
            ready.assert_called_with([33], [], [], 0.014)
            ready.reset_mock()
            host.drag = True
            host.wait_desktop(32)
            ready.assert_not_called()
            fallback.assert_called_with(host.touch, 32)

    def test_no_drag_throttling(self):
        touch = Mock()
        gate = main.Gate(touch)
        gate.enabled = True
        gate.intercept = EdgeFilter(lambda _: None)
        with patch.object(main.pacing, "wait_input") as wait:
            touch.read.return_value = (0, 0, 0)
            gate.read_quiet()
            wait.assert_not_called()
            touch.read.return_value = (80, 479, 1)
            gate.read_quiet()
            wait.assert_called_once_with(touch, 64)
            wait.reset_mock()
            touch.read.return_value = (80, 450, 1)
            gate.read_quiet()
            touch.read.return_value = (80, 424, 0)
            gate.read_quiet()
            wait.assert_not_called()
            gate.intercept = EdgeFilter(lambda _: None, lambda x, y, p: (x, y, p))
            gate.read_quiet()
            wait.assert_not_called()
            gate.overlay = SimpleNamespace(busy=True)
            gate.read_quiet()
            wait.assert_not_called()
            gate.overlay.busy = False
            gate.read_quiet()
            wait.assert_called_once_with(touch, 64)

    def test_quiet_protocol(self):
        class Input:
            def read_quiet(self):
                return 645, -5, 1

        s = session.Session("local_chat")
        s.sock = Mock()
        s.sock.recv.return_value = b"Z"
        with patch.object(session.select, "select", return_value=([s.sock], [], [])):
            for s.ready, s.frames in ((False, 1), (True, 0)):
                with self.assertRaises(ValueError):
                    s.step(None, Input())
            s.ready, s.frames = True, 1
            s.step(None, Input())
            s.sock.sendall.assert_called_with(session.POS.pack(639, 0, True))
            s.request_stop()
            s.step(None, Input())
            s.sock.sendall.assert_called_with(b"X")
            s.app_id = "minicpm_go"
            with self.assertRaises(ValueError):
                s.step(None, Input())


if __name__ == "__main__":
    unittest.main()
