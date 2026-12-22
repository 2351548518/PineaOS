"""Offline fixtures only. The Windows media probe is replaced for every test."""

from contextlib import redirect_stdout
import io
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import restore_kernel as recovery


class PinnedArchive(unittest.TestCase):
    @unittest.skipUnless(recovery.FW.exists(), "No local board recovery archive")
    def test_original_archive(self):
        self.assertEqual(recovery.verify_source(), recovery.FW / "boot/kernel.img")


class RecoveryTests(unittest.TestCase):
    def make_firmware(self):
        """Exercise the production verifier on a synthetic archive, including all 38 entries."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        firmware = Path(temporary.name).resolve()
        (firmware / "boot").mkdir()
        files = ["boot/kernel.img", "kernel.config", *("boot/" + n for n in recovery.MARKERS)]
        files += [f"module-{n}" for n in range(38 - len(files))]
        digests = {}
        for name in files:
            path = firmware / name
            data = ("synthetic fixture " + name).encode("ascii")
            path.write_bytes(data)
            digests[name] = hashlib.sha256(data).hexdigest()
        manifest = "".join(f"{digest}  {name}\n" for name, digest in digests.items()).encode(
            "ascii"
        )
        (firmware / "SHA256SUMS").write_bytes(manifest)
        self.enterContext(
            patch.multiple(
                recovery,
                FW=firmware,
                MANIFEST=hashlib.sha256(manifest).hexdigest(),
                KERNEL=digests["boot/kernel.img"],
                MARKERS={n: digests["boot/" + n] for n in recovery.MARKERS},
            )
        )

    def setUp(self):
        self.make_firmware()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.card = Path(temporary.name)
        guard = patch.object(recovery, "media", return_value=(self.card, "A"))
        self.media = guard.start()
        self.addCleanup(guard.stop)
        self.kernel = self.card / "kernel.img"
        self.kernel.write_bytes(b"old synthetic kernel")
        self.info = dict(
            type="Removable",
            bus="USB",
            fs="FAT32",
            first=1,
            second=True,
            size=100,
            volume="fixture",
            safe=True,
        )
        for name in recovery.MARKERS:
            shutil.copyfile(recovery.FW / "boot" / name, self.card / name)

    def recover(self, write=True, letter="X"):
        with redirect_stdout(io.StringIO()):
            recovery.recover(letter, write)

    def test_default_reads_only_pinned_archive(self):
        self.recover(False, None)
        with self.assertRaises(ValueError):
            self.recover(True, None)
        self.media.assert_not_called()

    def test_manifest_and_payload_tampering(self):
        with patch.object(recovery, "MANIFEST", "0" * 64):
            with self.assertRaises(ValueError):
                self.recover()
        original = recovery.digest

        def altered(path):
            return "1" * 64 if path.name == "kernel.config" else original(path)

        with patch.object(recovery, "digest", altered):
            with self.assertRaises(ValueError):
                self.recover()
        self.media.assert_not_called()

    def test_read_only_then_restore_then_no_op(self):
        before = set(self.card.iterdir())
        self.recover(False)
        self.assertEqual(set(self.card.iterdir()), before)
        self.assertEqual(self.kernel.read_bytes(), b"old synthetic kernel")
        self.recover()
        (backup,) = set(self.card.iterdir()) - before
        self.assertEqual(backup.suffix, ".bak")
        self.assertEqual(backup.read_bytes(), b"old synthetic kernel")
        self.assertEqual(recovery.digest(self.kernel), recovery.KERNEL)
        self.recover()
        self.assertEqual(set(self.card.iterdir()), before | {backup})

    def test_drive_and_media_rejections(self):
        self.assertEqual(recovery.parse_drive("e:\\"), "E")
        for value in ("", "E", "E:boot", "E:/boot", "\\\\server\\data", "\\\\?\\E:\\"):
            with self.assertRaises(ValueError):
                recovery.parse_drive(value)
        for key, value in (
            ("type", "Fixed"),
            ("bus", "SATA"),
            ("safe", False),
            ("fs", "NTFS"),
            ("first", 2),
            ("volume", ""),
            ("second", False),
        ):
            with self.assertRaises(ValueError):
                recovery.validate_media({**self.info, key: value})

    def test_wrong_markers(self):
        for name in recovery.MARKERS:
            marker = self.card / name
            original = marker.read_bytes()
            marker.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                self.recover()
            marker.write_bytes(original)
        self.assertEqual(len(list(self.card.iterdir())), 5)

    def test_hardlink_refused(self):
        os.link(self.kernel, self.card / "alias")
        with self.assertRaises(ValueError):
            self.recover()

    def test_swap_before_commit(self):
        self.media.side_effect = [(self.card, "A"), (self.card, "A"), (self.card, "B")]
        with self.assertRaises(ValueError):
            self.recover()
        self.assertEqual(self.kernel.read_bytes(), b"old synthetic kernel")

    def test_atomic_replace_failure_preserves_original(self):
        with patch.object(recovery.os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.recover()
        (backup,) = self.card.glob("*.bak")
        self.assertEqual(backup.read_bytes(), self.kernel.read_bytes())

    def test_bad_readback_is_reported(self):
        with patch.object(recovery.os, "replace", return_value=None):
            with self.assertRaisesRegex(ValueError, "readback"):
                self.recover()


if __name__ == "__main__":
    unittest.main()
