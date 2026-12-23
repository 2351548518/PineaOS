"""Test native vs managed routing and the deferred device boundary off board."""

import hashlib
from pathlib import Path
import runpy
import socket
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "frameworks/PineaSDK"
DESK = ROOT / "desktop/PineaDesk/app"

with mock.patch.object(sys, "path", [str(DESK), *sys.path]):
    session = runpy.run_path(str(DESK / "session.py"))
bridge = runpy.run_path(str(SDK / "app/studio_bridge.py"))


class NativeRouting(unittest.TestCase):
    def test_catalog_matches_drivers(self):
        app = runpy.run_path(str(SDK / "app/pinea_runtime.py"))
        bundle = runpy.run_path(str(SDK / "tools/assemble.py"))
        models = {n for n, v in app["DRIVERS"].items() if v == ("model", "ModelAdapter")}
        self.assertEqual(models, session["STUDIO_PAGES"])
        self.assertEqual(models, bundle["MODEL_APPS"])
        self.assertIn("studio_bridge.py", bundle["SDK_MODULES"])

    def test_operator_keeps_its_ticket_channel(self):
        for name in session["STUDIO_PAGES"]:
            desk = session["Standby"]()
            self.assertTrue(desk.take(name).native)
            self.assertFalse(desk.take(name, managed=True).native)
        self.assertFalse(desk.take("camera").native)

    def test_native_does_not_wake_spare(self):
        desk = session["Standby"]()
        spare = desk.spare = mock.Mock()
        self.assertTrue(desk.take("local_chat").native)
        spare.wake.assert_not_called()
        spare.close.assert_not_called()

    def test_old_bundle_missing_and_wrong_executable(self):
        resolve = session["studio_client"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "sdk/pinea-studio"
            path.parent.mkdir()
            params = {"SDK_ROOT": root, "sdk_ready": lambda name: True}
            with mock.patch.dict(resolve.__globals__, params):
                self.assertIsNone(resolve("local_chat"))
                path.write_bytes(b"unverified")
                with self.assertRaises(ValueError):
                    resolve("local_chat")
                self.assertIsNone(resolve("settings"))

    def test_cross_built_client_matches_pin(self):
        path = SDK / "build/host59/pinea-studio"
        if not path.exists():
            self.skipTest("Run the ARM64 SDK build to check the signed-off binary")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), session["STUDIO_DIGEST"])


class Bridge(unittest.TestCase):
    def test_requests_and_frames(self):
        handle = bridge["handle"]
        adapter = mock.Mock()
        adapter.request.return_value = ("progress", "准备中")
        self.assertEqual(handle(adapter, b"Apreview"), "progress\n准备中".encode())
        adapter.request.assert_called_once_with("ai", "preview")
        adapter.read.return_value = None
        self.assertEqual(handle(adapter, b"P"), b"")
        adapter.media.return_value = (1, 1, bytes(3))
        self.assertEqual(handle(adapter, b"M\0\2\0\1@picture"), b"\0\1\0\1" + bytes(3))

    def test_rejects_bad_media_and_unbounded_strings(self):
        adapter = mock.Mock()
        handle = bridge["handle"]
        for packet in (b"", b"Q", b"M\0\0\0\1@camera", b"M\0\1\0\1@other"):
            with self.assertRaises(ValueError):
                handle(adapter, packet)
        adapter.media.assert_not_called()
        for frame in [(1, 1, b""), (1, 2, bytes(6))]:
            adapter.media.return_value = frame
            with self.assertRaises(ValueError):
                handle(adapter, b"M\0\1\0\1@camera")
        adapter.read.return_value = ("data", "x" * bridge["LIMIT"])
        with self.assertRaises(ValueError):
            handle(adapter, b"P")

    @unittest.skipUnless(hasattr(socket, "MSG_WAITALL"), "Linux device stream")
    def test_eof_and_invalid_length_always_close_once(self):
        for length in [4, 0, bridge["LIMIT"] + 1]:
            adapter = mock.Mock()
            parent, child = socket.socketpair()
            with parent, child:
                parent.sendall(struct.pack("!I", length) + b"X")
                parent.shutdown(socket.SHUT_WR)
                if length == 4:
                    bridge["serve"](child, adapter)
                else:
                    with self.assertRaises(ValueError):
                        bridge["serve"](child, adapter)
            adapter.close.assert_called_once_with()
            adapter.request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
