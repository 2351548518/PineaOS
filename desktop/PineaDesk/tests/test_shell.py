"""In-memory desktop protocol, compression and event tests. No hardware access."""

import sys, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "app"), str(root / "native")]
from PIL import Image
import navigation, client, session, shell_core as core, native_blit


class BackProtocol(unittest.TestCase):
    def setUp(self):
        self.s = session.Session("benchmark")
        self.s.sock = Mock()
        self.touch = Mock()
        self.touch.read.return_value = (42, 52, True)
        self.display = Mock()
        sel = patch.object(session.select, "select", return_value=([self.s.sock], [], []))
        sel.start()
        self.addCleanup(sel.stop)

    def transact(self, op):
        self.s.sock.recv.return_value = op
        self.assertTrue(self.s.step(self.display, self.touch))
        return self.s.sock.sendall.call_args.args[0]

    def start(self):
        self.assertFalse(self.s.request_back())
        self.assertEqual(self.transact(b"I"), b"K")
        self.assertEqual(self.transact(b"V"), b"K")
        self.assertFalse(self.s.request_back())
        self.s.buffer = bytes(921600)
        self.assertEqual(self.transact(b"R"), b"K")

    def test_pump_back_only_on_next_input_transaction(self):
        self.start()
        self.assertTrue(self.s.request_back())
        self.assertEqual(self.transact(b"R"), b"K")
        self.assertEqual(self.transact(b"Z"), b"<")
        self.touch.read.assert_not_called()
        self.assertEqual(self.transact(b"T"), session.POS.pack(42, 52, True))
        self.assertFalse(self.s.stopping)
        self.assertFalse(self.s.back_pending)

    def test_during_read_is_immediate_and_not_repeated(self):
        self.start()

        def read():
            self.s.request_back()
            return 0, 0, False

        self.touch.read.side_effect = read
        self.assertEqual(self.transact(b"T"), b"<")
        self.touch.read.side_effect = None
        self.assertEqual(self.transact(b"T"), session.POS.pack(42, 52, True))
        self.s.request_back()
        self.s.request_stop()
        self.assertFalse(self.s.request_back())
        self.assertEqual(self.transact(b"Z"), b"X")

    def test_no_implicit_opt_in(self):
        with self.assertRaises(ValueError):
            self.transact(b"V")
        self.transact(b"I")
        self.s.app_id = "minicpm_go"
        with self.assertRaises(ValueError):
            self.transact(b"V")
        self.s.app_id = "camera"
        self.s.frames = 1
        self.assertFalse(self.s.request_back())
        with self.assertRaises(ValueError):
            self.transact(b"V")

    def test_client_single_use_semantic_back(self):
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
        link.recv.side_effect = lambda n: b"<" if sent[-1] in (b"T", b"Z") else b"K"

        def run(name):
            touch = m.touchscreen.TouchScreen()
            for read in (touch.read_quiet, touch.read):
                self.assertFalse(touch.pop_back())
                self.assertEqual(read(), [0, 0, 0])
                self.assertTrue(touch.pop_back())
                self.assertFalse(touch.pop_back())

        sdk = SimpleNamespace(BACK_INPUT=1, run_direct=run)
        with (
            patch.dict(sys.modules, {"maix": m, "pinea_runtime": sdk}),
            patch.object(client, "verified", return_value=True),
            patch.object(client.Path, "cwd", return_value=client.APPS / "benchmark"),
            patch.object(session, "sdk_ready", return_value=True),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(sys, "argv", []),
        ):
            client.serve("benchmark", link, bytearray(session.CAPACITY))
        self.assertEqual(sent, [b"I", b"V", b"Z", b"T"])


class Desktop(unittest.TestCase):
    @unittest.skipUnless(core._codec, "board codec required")
    def test_public_art_roundtrip(self):
        im = Image.new("RGB", (640, 480), "navy")
        im.info.update(clock=(1, 2, 3), icons=b"x" * (640 * 265 * 4), wall=b"y" * (640 * 265 * 3))
        im.putpixel((25, 25), (123, 22, 3))
        frozen = core.freeze(im)
        self.assertIsInstance(frozen, core.ColdImage)
        self.assertLess(len(frozen.pixels), 20000)
        recovered = frozen.restore()
        self.assertEqual(im.info, recovered.info)
        self.assertEqual(im.tobytes(), recovered.tobytes())
        frozen.pixels = frozen.pixels[:-17]
        with self.assertRaises(ValueError):
            frozen.restore()

    @unittest.skipUnless(hasattr(native_blit._lib, "pinea_edge"), "native library")
    def test_edge_matches_fallback(self):
        old = navigation.native_edge
        self.addCleanup(setattr, navigation, "native_edge", old)
        core.connect(native_blit)
        fn = navigation.native_edge
        self.assertIsNotNone(fn)
        for x in (0, 21, 22, 617, 618, 639):
            for y in (0, 23, 24, 455, 456, 479):
                for dx in (-90, -60, -59, 0, 59, 60, 90):
                    for dy in (-72, -58, -57, 0, 57, 58, 72):
                        navigation.native_edge = None
                        want = navigation.edge(x, y, dx, dy)
                        navigation.native_edge = fn
                        self.assertEqual(navigation.edge(x, y, dx, dy), want)


if __name__ == "__main__":
    unittest.main()
