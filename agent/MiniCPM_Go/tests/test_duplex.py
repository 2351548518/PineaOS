"""Local audio protocol, privacy and lifecycle checks. No hardware is opened."""

import asyncio, os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import duplex, live, media_diag


class DuplexTests(unittest.IsolatedAsyncioTestCase):
    def test_slots(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("needs NumPy")
        raw = np.array([(80, 40, 0, 0), (-160, -120, 0, 0)], dtype="<i2")
        self.assertEqual(
            np.frombuffer(media_diag.decode_capture(raw.tobytes()), "<i2").tolist(), [60, -140]
        )
        raw[0, 2] = 91
        self.assertRaises(ValueError, media_diag.decode_capture, raw.tobytes())
        self.assertRaises(ValueError, media_diag.decode_capture, b"x")

    async def test_duplex_and_mute(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("needs NumPy")
        d = live.DeviceMedia()
        native = Mock()
        native.read = AsyncMock(return_value=b"\x01\x00" * 1600)
        native.write = AsyncMock()
        with (
            patch.object(duplex, "Duplex", return_value=native),
            patch.object(live.asyncio, "create_subprocess_exec") as fallback,
        ):
            await d.open()
            await d.play(b"example")
            native.write.assert_awaited_once_with(b"example")
            d.echo_until = 1e12
            output, _ = await d.sample(SimpleNamespace(muted=False))
            self.assertEqual(len(output), 64000)
            self.assertTrue(any(output))
            output, _ = await d.sample(SimpleNamespace(muted=True))
            self.assertFalse(any(output))
            fallback.assert_not_called()
            await d.silence()
            native.silence.assert_called_once()
            await d.close()
            native.close.assert_called_once()

    async def test_interrupt_discards_remaining_chunks(self):
        api = Mock()
        with patch.object(duplex, "bind", return_value=api):
            d = duplex.Duplex()

            def push(*args):
                d.silence()
                return 0

            api.go_push.side_effect = push
            await d.write(bytes(50000))
            self.assertEqual(api.go_push.call_count, 1)
            d.close()
            d.close()
            api.go_close.assert_called_once()
            with self.assertRaises(RuntimeError):
                await d.read()

    def test_filter_unsigned_errors(self):
        for code in (-1, -2, -3, -4):
            self.assertRaises(RuntimeError, duplex.check, code)
        self.assertEqual(duplex.check(1), 1)


if __name__ == "__main__":
    unittest.main()
