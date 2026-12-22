"""Synthetic NV21 and still-image tests. No SDK, camera, audio or media files."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
import capture_adapter as cap


def reference(raw, w, h, text):
    # Version 27's bytearray path, including the neutral interleaved chroma.
    mask = Image.new("L", (132, 16), 24)
    ImageDraw.Draw(mask).text((5, 2), text, fill=234)
    ink = mask.resize((264, 32), Image.Resampling.NEAREST).tobytes()
    out = bytearray(raw)
    for i in range(32):
        pos = (h - 54 + i) * w + 20
        out[pos : pos + 264] = ink[264 * i : 264 * (i + 1)]
    for i in range(16):
        pos = (h + (h - 54) // 2 + i) * w + 20
        out[pos : pos + 264] = b"\x80" * 264
    return bytes(out)


class Picture:
    def __init__(self, w, h, raw):
        self.w, self.h, self.raw = w, h, raw
        self.resizes = self.reads = 0

    def width(self):
        return self.w

    def height(self):
        return self.h

    def to_bytes(self):
        self.reads += 1
        return self.raw

    def resize(self, w, h):
        self.resizes += 1
        return Picture(w, h, self.raw[:1] * (w * h * 3))

    def to_jpeg(self, quality):
        return self


class CameraHotPath(unittest.TestCase):
    def setUp(self):
        self.a = cap.CaptureAdapter()
        self.a.primary = Mock()
        image = SimpleNamespace(
            Format=SimpleNamespace(FMT_YVU420SP=9, FMT_RGB888=3),
            from_bytes=lambda w, h, fmt, data: (w, h, fmt, data),
        )
        self.image = image
        maix = patch.dict(sys.modules, {"maix": SimpleNamespace(image=image)})
        maix.start()
        self.addCleanup(maix.stop)
        self.addCleanup(self.a.close)

    def test_stamp_exact_on_all_sizes_and_resolution_changes_in_same_second(self):
        instant = datetime(2026, 12, 20, 23, 59, 59)
        self.a.options["stamp"] = 1
        with patch.object(cap, "datetime") as clock:
            clock.now.return_value = instant
            for w, h in cap.SIZES:
                with self.subTest(size=(w, h)):
                    raw = bytes(range(256)) * (w * h * 3 // 2 // 256)
                    self.assertEqual(len(raw), w * h * 3 // 2)
                    pic = Picture(w, h, raw)
                    self.a.primary.read.return_value = pic
                    rows = None
                    for i in range(2):
                        expected = reference(pic.raw, w, h, instant.strftime("%Y-%m-%d  %H:%M:%S"))
                        self.assertTrue(self.a._read_full() == (w, h, 9, expected))
                        if i:
                            self.assertIs(rows, self.a.stamp_rows)
                        else:
                            rows = self.a.stamp_rows
                        pic.raw = b"\xf7" * len(raw)
            clock.now.return_value = instant + timedelta(seconds=1)
            next_text = clock.now.return_value.strftime("%Y-%m-%d  %H:%M:%S")
            self.assertTrue(self.a._read_full()[3] == reference(pic.raw, w, h, next_text))
            self.assertIsNot(rows, self.a.stamp_rows)
            self.assertEqual(sum(len(patch) for _, patch in self.a.stamp_rows), 264 * 48)
            self.assertTrue(all(type(p) is bytes for _, p in self.a.stamp_rows))
        self.a.close()
        self.assertIsNone(self.a.stamp_rows)

    def test_unstamped_returns_original_and_short_buffer_is_rejected(self):
        pic = Picture(1280, 720, b"too short")
        self.a.primary.read.return_value = pic
        self.assertIs(self.a._read_full(), pic)
        self.assertEqual(pic.reads, 0)
        self.a.options["stamp"] = 1
        with self.assertRaises(ValueError):
            self.a._read_full()

    def test_only_static_rail_is_cached_and_live_preview_stays_fresh(self):
        still = self.a.thumb = Picture(192, 108, b"a")
        pic = self.a.frame = Picture(96, 54, b"x")
        small = self.a.media("@thumb", 96, 54)
        self.assertEqual(small, (96, 54, b"a" * (96 * 54 * 3)))
        for n in range(60):
            self.assertIs(small, self.a.media("@thumb", 96, 54))
            pic.raw = bytes([n]) * (96 * 54 * 3)
            self.assertEqual(self.a.media("@camera", 96, 54), (96, 54, pic.raw))
        self.assertEqual((still.resizes, pic.reads), (1, 60))
        self.assertEqual(self.a.media("@thumb", 32, 18), (32, 18, b"a" * (32 * 18 * 3)))
        self.assertIs(small, self.a.media("@thumb", 96, 54))
        with patch.object(self.a, "_open"):
            self.assertEqual(self.a.request("model", "camera"), ("vision", "ready"))
        self.assertIsNone(self.a._rail_thumb)
        self.assertIsNone(self.a.media("@thumb", 96, 54))
        self.assertIsNone(self.a.media("@camera", 96, 54))

    def test_replace_only_after_successful_publication(self):
        self.a.thumb = Picture(192, 108, b"a")
        previous = self.a.media("@thumb", 96, 54)
        self.a.primary.read.return_value = Picture(1280, 720, b"b")
        self.image.from_bytes = lambda w, h, fmt, data: Picture(w, h, b"b")
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(self.a, "_dir", return_value=Path(folder)),
            patch.object(cap.shutil, "disk_usage", return_value=SimpleNamespace(free=128 * cap.MB)),
            patch.object(cap, "_write"),
            patch.object(Image, "open"),
            patch.object(cap, "_publish") as publish,
        ):
            publish.side_effect = OSError()
            self.assertEqual(self.a.request("capture", "photo"), ("capture", "error"))
            self.assertIs(previous, self.a.media("@thumb", 96, 54))
            publish.side_effect = None
            self.assertEqual(self.a.request("capture", "photo"), ("capture", "photo"))
            self.assertIsNone(self.a._rail_thumb)
            self.assertEqual(self.a.media("@thumb", 96, 54), (96, 54, b"b" * (96 * 54 * 3)))
        self.a.close()
        self.assertIsNone(self.a.thumb)
        self.assertIsNone(self.a._rail_thumb)


if __name__ == "__main__":
    unittest.main()
