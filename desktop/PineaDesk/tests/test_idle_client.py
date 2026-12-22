"""Exercise the hosted Go direct RGB and idle-input protocols without devices."""

from pathlib import Path
import sys, time, unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import client, main, session


class IdleClient(unittest.TestCase):
    def test_host_waits_only_when_unchanged_and_unblocked(self):
        touch = Mock()
        touch.read.return_value = (46, 66, 1)
        gate = main.Gate(touch)
        gate.enabled = True
        with patch.object(main.pacing, "wait_input") as wait, patch.object(time, "sleep"):
            self.assertFalse(gate.read_idle()[2])
            wait.assert_not_called()
            touch.read.return_value = (46, 66, 0)
            self.assertFalse(gate.read_idle()[2])
            wait.assert_not_called()
            touch.read.return_value = (48, 70, 1)
            self.assertEqual(gate.read_idle(), (48, 70, 1))
            wait.assert_called_once()
            self.assertLessEqual(wait.call_args.args[1], 100)

    def test_confirmation_handshake_and_stop(self):
        class Input:
            def read_idle(self):
                return (712, -40, 1)

            def read(self):
                return (0, 0, 0)

        s = session.Session("minicpm_go")
        s.sock = Mock()
        s.sock.recv.return_value = b"J"
        with patch.object(session.select, "select", return_value=([s.sock], [], [])):
            with self.assertRaises(ValueError):
                s.step(Mock(), Input())
            s.ready = True
            with self.assertRaises(ValueError):
                s.step(Mock(), Input())
            s.frames = 1
            s.step(Mock(), Input())
            s.sock.sendall.assert_called_once_with(session.POS.pack(639, 0, 1))
            s.app_id = "imu_ahrs"
            with self.assertRaises(ValueError):
                s.step(Mock(), Input())
            s.app_id = "minicpm_go"
            s.request_stop()
            s.step(Mock(), Input())
            self.assertEqual(s.sock.sendall.call_args.args, (b"X",))

    def test_go_return_hint_never_ends_the_session_before_cleanup(self):
        s = session.Session("minicpm_go")
        s.sock = Mock()
        s.sock.recv.return_value = b"H"
        with patch.object(session.select, "select", return_value=([s.sock], [], [])):
            with self.assertRaises(ValueError):
                s.step(Mock(), Mock())
            s.ready = True
            s.frames = 1
            self.assertTrue(s.step(Mock(), Mock()))
            self.assertTrue(s.leaving)
            self.assertFalse(s.stopping or s.finished)
            s.sock.sendall.assert_called_once_with(b"K")
            s.app_id = "benchmark"
            with self.assertRaises(ValueError):
                s.step(Mock(), Mock())
            s.app_id = "minicpm_go"
            s.sock.recv.return_value = b"E"
            self.assertFalse(s.step(Mock(), Mock()))
            self.assertTrue(s.finished)

    def test_emulated_client_writes_exact_rgb_and_reads_one_event(self):
        m = SimpleNamespace(
            app=Mock(),
            display=SimpleNamespace(),
            touchscreen=SimpleNamespace(),
            image=Mock(),
            err=Mock(),
            comm=Mock(),
            key=Mock(),
        )
        sent = []
        link = Mock()
        link.sendall.side_effect = sent.append
        link.recv.side_effect = lambda n: session.POS.pack(25, 48, 1) if sent[-1] == b"J" else b"K"
        raw = bytes([1, 2, 3]) * (640 * 480)
        frame = bytearray(session.CAPACITY)

        def simulate(*args, **kw):
            screen = m.display.Display(640, 480)
            self.assertTrue(type(screen).pinea_rgb)
            with self.assertRaises(RuntimeError):
                screen.show_rgb(raw)
            touch = m.touchscreen.TouchScreen()
            with self.assertRaises(ValueError):
                screen.show_rgb(raw[:-1])
            screen.show_rgb(raw)
            self.assertEqual(touch.read_idle(), [25, 48, 1])
            self.assertEqual(frame[: len(raw)], raw)
            self.assertEqual(frame[len(raw) :], bytes(session.CAPACITY - len(raw)))
            screen.close()
            with self.assertRaises(RuntimeError):
                screen.show_rgb(raw)

        with (
            patch.dict(sys.modules, {"maix": m}),
            patch.object(client, "verified", return_value=True),
            patch.object(client.Path, "cwd", return_value=client.APPS / "minicpm_go"),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(sys, "argv", []),
            patch.object(client.runpy, "run_path", side_effect=simulate),
        ):
            client.serve("minicpm_go", link, frame)
        self.assertEqual(sent, [b"I", b"R", b"J"])
        m.image.from_bytes.assert_not_called()

    def test_paused_cache_only_preserves_return_page(self):
        host = main.Host.__new__(main.Host)
        host.home_image = object()
        host.pixels = [(host.home_image, b"home")]
        host.pages = {0: (host.home_image, []), 1: (object(), [])}
        host.openings = {"chat": object()}
        host.release_animation()
        self.assertEqual(host.pixels, [])
        self.assertEqual(host.openings, {})
        self.assertEqual(list(host.pages), [0])


if __name__ == "__main__":
    unittest.main()
