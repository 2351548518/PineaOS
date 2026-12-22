"""Launcher artwork ownership and allocator regressions."""

from pathlib import Path
from unittest.mock import patch
import sys, unittest

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "app"), str(root / "native")]
import desktop_ui as ui, native_blit, shell_core as core
from PIL import Image


class Artwork(unittest.TestCase):
    def test_strips(self):
        for theme in range(len(ui.SCENES)):
            expected = ui._paint_sky(theme)
            cached = ui._strips(theme)
            self.assertEqual(tuple(map(len, cached)), (234240, 508800, 178560))
            self.assertTrue(b"".join(cached) == expected.tobytes())
            self.assertIs(cached[1], ui._grid_sky(theme))
            desktop = ui.Desktop()
            desktop.theme = theme
            canvas = desktop.draw([], 0)
            canvas.paste((1, 2, 3), (0, 0, 640, 480))
            self.assertTrue(ui._panorama(theme).tobytes() == expected.tobytes())
            self.assertIs(ui._strips(theme), cached)
        self.assertEqual(ui._strips.cache_info().currsize, 1)

    @unittest.skipIf(core._codec is None, "LZ4 unavailable")
    def test_decode_private_bytes(self):
        raw = b"abcdefg" * 70000
        compressed = core._encode(raw)
        self.assertTrue(compressed)
        for api in (None, native_blit._BYTES_API):
            with patch.object(native_blit, "_BYTES_API", api):
                first = core._decode(compressed, len(raw))
                with self.assertRaises(ValueError):
                    core._decode(compressed, len(raw) - 5)
                with self.assertRaises(ValueError):
                    core._decode(compressed, len(raw) + 5)
                self.assertTrue(core._decode(compressed, len(raw)) == raw == first)
                self.assertIsInstance(first, bytes)
