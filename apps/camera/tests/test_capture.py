"""Camera guardrails, no real sensor, audio, installed directories or network."""

import os, sys, unittest, tempfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
import capture_adapter as cap


class Camera(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.a = cap.CaptureAdapter((self.root / "p", self.root / "m"))
        self.addCleanup(self.a.close)

    def test_retry_resets_sensitive_choices(self):
        self.a.options.update(audio=1, raw=1, resolution=2, light=1)
        self.a.thumb = object()
        lamp = self.a.light = Mock()
        with patch.object(self.a, "_open"):
            self.assertEqual(self.a.request("model", "camera"), ("vision", "ready"))
        lamp.off.assert_called_once()
        self.assertIsNone(self.a.thumb)
        self.assertEqual({k: v for k, v in self.a.options.items() if v}, {"resolution": 1})

    def test_refuse_invalid_and_busy(self):
        self.a.primary = Mock()
        for row in ("audio 3", "raw -1", "ev 3", "bitrate 300", "stamp 1x", "foo 1"):
            self.assertEqual(self.a.request("option", row), ("option", "error"))
        self.a.paused = True
        self.assertEqual(self.a.request("capture", "start"), ("capture", "busy"))
        self.assertFalse(any(self.root.iterdir()))

    def test_movies_and_stills_use_distinct_dates(self):
        self.assertEqual(self.a._dir(False).parent, self.root / "p")
        self.assertEqual(self.a._dir(True).parent, self.root / "m")

    @unittest.skipUnless(os.name == "posix", "requires POSIX hard links and fsync")
    def test_publication_never_overwrites(self):
        dest = self.root / "file.jpg"
        temp = self.root / "partial"
        cap._write(temp, b"first")
        cap._publish(temp, dest)
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            cap._publish(temp, dest)
        self.assertEqual(dest.read_bytes(), b"first")

    @unittest.skipUnless(os.name == "posix", "requires symlinks")
    def test_reject_symlink_folder(self):
        (self.root / "p").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            self.a._dir(False)

    def test_container_rejects_empty_or_truncated_movie(self):
        dest = self.root / "clip.mp4"

        def atom(kind, sz):
            return (sz + 8).to_bytes(4, "big") + kind + b"a" * sz

        data = atom(b"ftyp", 20) + atom(b"mdat", 1150) + atom(b"moov", 54)
        dest.write_bytes(data)
        self.assertTrue(cap._valid_movie(dest))
        for bad in (data[:-2], data[28:], b"", b"\0" * 1200, atom(b"ftyp", 1024)):
            dest.write_bytes(bad)
            self.assertFalse(cap._valid_movie(dest))


if __name__ == "__main__":
    unittest.main()
