"""A queued sensor event cannot keep the UI awake during an owned gesture."""

import select
import socket
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import main, shell_core, buddy_io


class WaitDuringGesture(unittest.TestCase):
    def pair(self):
        sockets = (
            socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            if sys.platform == "linux"
            else socket.socketpair()
        )
        for s in sockets:
            self.addCleanup(s.close)
        sockets[0].setblocking(False)
        return sockets

    def setUp(self):
        self.touch, self.finger = self.pair()
        self.channel, self.sender = self.pair()
        cam = buddy_io.Camera.__new__(buddy_io.Camera)
        cam.sock, cam.ready = self.channel, True
        cam.proc = NS(poll=lambda: None)
        cam.timeout = time.monotonic() + 20
        self.received = []
        h = self.host = main.Host.__new__(main.Host)
        h.core = shell_core
        h.touch_wait_fd = self.touch.fileno()
        h.pressed = h.drag = h.confirm = h.current = None
        h.error = h.wait_lift = h.ending = False
        h.ui = NS(settings=False, banner=None)
        h.buddy = NS(
            sensor=cam,
            jump=0,
            opened=False,
            lens_request=False,
            tick=lambda: self.received.append(cam.poll(time.monotonic())),
        )
        h.controls = NS(busy=False, moving=False)
        self.calls = []
        self.rust = None
        if sys.platform == "linux":
            import native_blit

            self.rust = getattr(native_blit._lib, "pinea_wait_input", None)
        stub = patch.object(shell_core, "_native", NS(pinea_wait_input=self.poll))
        stub.start()
        self.addCleanup(stub.stop)

    def poll(self, fd, peer, ms, flags):
        self.assertEqual(fd, self.touch.fileno())
        if self.rust is not None:
            result = self.rust(fd, peer, ms, flags)
        else:
            fds = [self.touch] if peer < 0 else [self.touch, self.channel]
            ready = select.select(fds, [], [], ms / 1000)[0]
            result = int(self.touch in ready) + 2 * int(self.channel in ready)
        self.calls.append((peer, result))
        return result

    def test_touch_still_wakes_and_release_consumes_packet_once(self):
        h = self.host
        for attr, value in (
            ("pressed", (12, 9, 0)),
            ("drag", {"x": 251}),
            ("pull", [1]),
            ("controls", NS(busy=True, moving=True)),
            ("controls", NS(busy=True, moving=False)),
        ):
            with self.subTest(owner=attr):
                self.sender.sendall(b"wave")
                with patch.object(h, attr, value):
                    h.wait_desktop(7)
                    self.assertEqual(self.calls[-1], (-1, 0))
                    self.finger.sendall(b"up")
                    h.wait_desktop(7)
                    self.assertEqual(self.calls[-1], (-1, 1))
                    self.assertEqual(self.touch.recv(8), b"up")
                h.wait_desktop(85)
                self.assertEqual(self.calls[-1], (self.channel.fileno(), 2))
                h.companion_tick()
                self.assertEqual(self.received, ["wave"])
                self.received.clear()
                self.assertFalse(select.select([self.channel], [], [], 0)[0])

    def test_fallback_retains_heartbeat_until_owner_releases(self):
        h = self.host
        h.core = None
        h.touch = object()
        self.sender.sendall(b"alive")
        with patch.object(main.pacing, "wait_input") as fallback:
            for attr, value in (("pull", [1]), ("controls", NS(busy=True, moving=False))):
                with patch.object(h, attr, value):
                    h.wait_desktop(85)
                fallback.assert_called_once_with(h.touch, 85)
                fallback.reset_mock()
        self.assertTrue(select.select([self.channel], [], [], 0)[0])
        h.companion_tick()
        self.assertEqual(self.received, [None])
        self.assertFalse(select.select([self.channel], [], [], 0)[0])


if __name__ == "__main__":
    unittest.main()
