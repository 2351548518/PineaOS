"""Isolated IPC tests for Linux hosts and ARM64 staging. No device opens."""

from contextlib import ExitStack
from pathlib import Path
import argparse
import errno
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if (HERE / "sdk").exists():
    sys.path.insert(0, str(HERE / "sdk"))
else:
    sys.path[:0] = [str(ROOT / "hardware/clients"), str(ROOT / "desktop/PineaDesk/app")]
import pinea_device
import pacing


class Services(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.paths = {}
        for name in ("camera", "audio", "power"):
            path = str(self.directory / ("pinea-" + name + ".sock"))
            self.paths[name] = path
            proc = stack.enter_context(
                subprocess.Popen([BIN / ("pinea-" + name), "--listen", path])
            )
            stack.callback(proc.terminate)
            for _ in range(200):
                self.assertIsNone(proc.poll())
                if Path(path).exists():
                    break
                time.sleep(0.01)
            self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
        stack.enter_context(patch.object(pinea_device, "_SOCKET_DIR", str(self.directory)))

    def query(self, which, message):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
            stream.settimeout(2)
            stream.connect(self.paths[which])
            stream.sendall(message + b"\n")
            if message.startswith(b"HOLD "):
                return stream.recv(1)
            with stream.makefile("rb") as reader:
                return reader.readline(64)

    def idle(self, name):
        for _ in range(100):
            if self.query(name, b"STATUS") == b"S1 0\n":
                return
            time.sleep(0.01)
        self.fail("lease was not released: " + name)

    def test_atomic_claim_and_rollback(self):
        leases = pinea_device.acquire("camera")
        self.assertEqual(len(leases), 1)
        try:
            with self.assertRaises(OSError) as fail:
                pinea_device.acquire("speaker", "microphone", "camera", "npu")
            self.assertEqual(fail.exception.errno, errno.EBUSY)
            self.idle("audio")
            self.assertEqual(self.query("camera", b"STATUS"), b"S1 1\n")
            self.assertEqual(self.query("camera", b"HOLD npu"), b"Y")
        finally:
            pinea_device.release(leases)
        self.idle("camera")
        full = pinea_device.acquire("microphone", "camera", "npu", "speaker")
        try:
            self.assertEqual(len(full), 2)
            for name in ("audio", "camera"):
                self.assertEqual(self.query(name, b"STATUS"), b"S1 3\n")
        finally:
            pinea_device.release(full)
        self.idle("audio")
        self.idle("camera")

    def test_immediate_handoff(self):
        for _ in range(50):
            handles = pinea_device.acquire("camera", "npu", "speaker")
            pinea_device.release(handles)
            self.assertEqual(self.query("camera", b"STATUS"), b"S1 0\n")
            self.assertEqual(self.query("audio", b"STATUS"), b"S1 0\n")

    def test_activation_from_inherited_listener(self):
        # Emulate systemd activation in a fresh interpreter. No system units changed.
        folder = self.directory / "cold"
        folder.mkdir()
        path = self.paths["inherited"] = str(folder / "pinea-camera.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(path)
            listener.listen(4)
            code = (
                "import os,sys; os.dup2(int(sys.argv[1]),3); os.set_inheritable(3,True);"
                "os.environ.update(LISTEN_FDS='1', LISTEN_PID=str(os.getpid()));"
                "import time; time.sleep(0.6); os.execv(sys.argv[2],sys.argv[2:])"
            )
            fd = listener.fileno()
            with subprocess.Popen(
                [sys.executable, "-I", "-c", code, str(fd), BIN / "pinea-camera"], pass_fds=[fd]
            ) as child:
                try:
                    with patch.object(pinea_device, "_SOCKET_DIR", str(folder)):
                        leases = pinea_device.acquire("camera", "npu")
                        try:
                            self.assertEqual(len(leases), 1)
                            self.assertEqual(self.query("inherited", b"HOLD camera"), b"B")
                        finally:
                            pinea_device.release(leases)
                    self.idle("inherited")
                finally:
                    child.terminate()

    def test_disconnect_and_invalid_commands(self):
        self.assertEqual(self.query("audio", b"HOLD camera"), b"E")
        self.assertEqual(self.query("power", b"HOLD npu"), b"E")
        self.assertEqual(self.query("camera", b"HOLD camera,camera"), b"E")
        with subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-c",
                "import socket,sys,time;s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);"
                "s.sendall(b'HOLD camera\\n');print(s.recv(1).decode(),flush=True);time.sleep(4)",
                self.paths["camera"],
            ],
            stdout=subprocess.PIPE,
        ) as client:
            self.assertEqual(client.stdout.readline(), b"Y\n")
            self.assertEqual(self.query("camera", b"HOLD camera"), b"B")
            client.kill()
        self.idle("camera")
        self.assertEqual(self.query("camera", b"HOLD camera"), b"Y")

    def test_power_reply_and_compatibility(self):
        tag, level, charging, temp, freq = self.query("power", b"READ").split()
        self.assertEqual(tag, b"P1")
        self.assertIn(charging, (b"0", b"1"))
        for value, limit in ((level, 100), (temp, 150000), (freq, 5000000)):
            self.assertTrue(-1 <= int(value) <= limit)
        with patch.object(pacing, "POWER_SOCKET", self.paths["power"]):
            self.assertEqual(pacing.power_meter(), pacing.battery())
        with patch.object(pinea_device, "_SOCKET_DIR", str(self.directory / "missing")):
            self.assertEqual(pinea_device.acquire("camera", "microphone"), [])
        with patch.object(pacing, "POWER_SOCKET", str(self.directory / "missing")):
            self.assertEqual(pacing.power_meter(), pacing.battery())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT / "services/target/debug")
    BIN = parser.parse_args().bin.resolve()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
