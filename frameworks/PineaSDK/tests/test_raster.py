"""Desktop-safe tests of the in-memory raster bridge. No drivers or real user text."""

import ctypes as C
import gc
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
source = ROOT / "PineaSDK/app/pinea_runtime.py"
if not source.is_file():
    source = ROOT / "candidate/sdk/pinea_runtime.py"
spec = importlib.util.spec_from_file_location("raster_test_subject", source)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class RasterTests(unittest.TestCase):
    def page(self, name="benchmark"):
        lib = Mock()
        lib.pd_start.return_value = 123
        adapter = Mock()
        with patch.object(runtime, "_lib", return_value=lib):
            page = runtime.Application(name, adapter=adapter)
        self.addCleanup(page.close)
        return page

    def paint(self, page, kind, key, width=64, height=16):
        raw = key.encode()
        bitmap = runtime.Bitmap()
        result = page.raster(kind, raw, len(raw), width, height, C.byref(bitmap))
        self.assertEqual(1, result)
        self.assertEqual(bitmap.size, bitmap.width * bitmap.height * (1 if not kind else 3))
        # Simulate the Rust reader right after the native callback returns.
        gc.collect()
        return C.string_at(bitmap.data, bitmap.size)

    def test_static_mask_reuses_descriptor(self):
        page = self.page()
        with patch.object(runtime, "_label", return_value=(3, 2, b"\x00A\x00B\xffZ")) as renderer:
            for _ in range(3):
                self.assertEqual(self.paint(page, 0, "静态"), b"\x00A\x00B\xffZ")
            renderer.assert_called_once_with("静态", 64, 16)
            self.paint(page, 0, "静态", width=60)
            self.paint(page, 0, "静态", height=15)
            self.assertEqual(renderer.call_count, 3)
            self.assertEqual(page.labels, 5)
        page.close()
        self.assertEqual(page.mask.cache_info().currsize, 0)
        self.assertIsNone(page.hold)
        self.assertIsNone(page.raster)
        page.close()
        page.lib.pd_close.assert_called_once_with(123)

    def test_private_text_is_never_in_cache(self):
        for name in ("ocr", "scan_qrcode"):
            page = self.page(name)
            with patch.object(runtime, "_label", return_value=(1, 1, b"0")) as renderer:
                for _ in range(2):
                    self.paint(page, 0, "合成样本")
                    self.assertEqual(page.mask.cache_info().currsize, 0)
                for _ in range(2):
                    self.paint(page, 0, "暂停")
                self.assertEqual(page.mask.cache_info().currsize, 1)
                self.assertEqual(renderer.call_count, 3)

    def test_media_never_reuses_old_bytes(self):
        page = self.page("camera")
        page.adapter.media.side_effect = ((2, 1, bytes(range(6))), (2, 1, bytes(range(6, 12))))
        for i in range(2):
            self.assertEqual(self.paint(page, 1, "@camera"), bytes(range(i * 6, i * 6 + 6)))
        self.assertEqual(page.mask.cache_info().currsize, 0)
        self.assertEqual(page.media_count, 2)
        self.assertEqual(page.errors, 0)

    def test_frame_failure_drops_borrowed_storage(self):
        page = self.page("camera")
        page.adapter.media.return_value = (2, 1, b"abcdef")
        self.paint(page, 2, "@camera")
        self.assertIsNotNone(page.hold)
        page.lib.pd_frame.side_effect = RuntimeError("test failure")
        with self.assertRaises(RuntimeError):
            page.frame()
        self.assertIsNone(page.hold)

    def test_invalid_callback_cannot_supply_an_image(self):
        page = self.page()
        bitmap = runtime.Bitmap()
        self.assertEqual(0, page.raster(0, b"\xfe", 1, 80, 18, C.byref(bitmap)))
        self.assertFalse(bitmap.data)
        self.assertEqual(page.errors, 1)
        self.assertEqual(page.mask.cache_info().currsize, 0)


if __name__ == "__main__":
    unittest.main()
