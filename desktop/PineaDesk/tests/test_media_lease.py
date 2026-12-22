"""Media arbitration tests use fresh temporary directories and no devices."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import buddy_io as bio


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.path = self.base / "busy"
        self.lease = self.new()
        self.addCleanup(self.lease.release)

    def new(self):
        return bio.MediaLease(self.path, self.base)


class Publication(Fixture):
    def test_pid_and_sidecar_precede_exclusive_publication(self):
        link = os.link

        def publish(pin, busy):
            st = pin.stat()
            self.assertFalse(busy.exists())
            self.assertEqual(pin.read_bytes(), str(os.getpid()).encode("ascii"))
            self.assertEqual(bio.read(self.lease.owner), [st.st_dev, st.st_ino, str(os.getpid())])
            link(pin, busy)

        with patch.object(os, "link", side_effect=publish) as event:
            self.lease.acquire()
        event.assert_called_once()
        self.assertTrue(self.path.samefile(self.lease.pin))
        self.assertEqual(self.lease.token_at_path(), bio.read(self.lease.owner))
        self.lease.release()
        self.lease.release()
        self.assertFalse(list(self.base.iterdir()))

    def test_foreground_claim_wins_during_preparation(self):
        def claim(pin, busy):
            busy.write_bytes(b"73")
            raise FileExistsError

        with patch.object(os, "link", side_effect=claim):
            with self.assertRaises(bio.MediaBusy):
                self.lease.acquire()
        self.assertEqual(self.path.read_bytes(), b"73")
        self.assertFalse(self.lease.owner.exists())
        self.assertFalse(self.lease.pin.exists())

    def test_write_sync_and_link_failures_leave_no_public_marker(self):
        for func in ("write", "fsync", "link"):
            with self.subTest(func=func), patch.object(os, func, side_effect=OSError("I/O error")):
                with self.assertRaises(OSError):
                    self.lease.acquire()
            self.assertFalse(list(self.base.iterdir()))
            self.assertIsNone(self.lease.hold)
            self.assertIsNone(self.lease.token)

    def test_empty_or_corrupt_public_marker_alone_is_never_evidence(self):
        for value in (b"", b"\xff" * 7, b"123", b" "):
            self.path.write_bytes(value)
            self.lease.owner.write_bytes(b"\xff" * 21)
            self.lease.recover()
            with self.assertRaises(bio.MediaBusy):
                self.lease.acquire()
            self.assertEqual(self.path.read_bytes(), value)
            self.assertEqual(self.lease.owner.read_bytes(), b"\xff" * 21)

    def test_second_owner_and_repeated_recovery_preserve_active_lease(self):
        self.lease.acquire()
        other = self.new()
        for _ in range(3):
            self.lease.recover()
            other.recover()
            with self.assertRaises(bio.MediaBusy):
                other.acquire()
            self.assertEqual(self.lease.token, other.token_at_path())
            self.assertEqual(self.lease.token, bio.read(other.owner))
        self.assertIsNone(other.hold)

    def test_replacement_with_identical_pid_preserved(self):
        self.lease.acquire()
        pid = self.path.read_bytes()
        self.path.unlink()
        self.path.write_bytes(pid)
        self.lease.release()
        self.new().recover()
        self.assertEqual(self.path.read_bytes(), pid)


@unittest.skipUnless(sys.platform == "linux", "Linux process and kernel-lock semantics")
class KernelRecovery(Fixture):
    def crashed_holder(self):
        # Deliberately skip release in a separate process, without opening media.
        code = """import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from buddy_io import MediaLease
base=Path(sys.argv[2])
lease=MediaLease(base/"busy",base)
lease.acquire()
os._exit(0)"""
        subprocess.run(
            [sys.executable, "-IBc", code, str(APP), str(self.base)], check=True, timeout=8
        )
        self.assertTrue(self.path.samefile(self.lease.pin))

    def test_crash_releases_kernel_lock(self):
        self.crashed_holder()
        self.lease.acquire()
        self.assertEqual(self.lease.token_at_path(), self.lease.token)
        self.lease.release()
        self.assertFalse(list(self.base.iterdir()))

    def test_corruption_only_recovered_after_owner_exits(self):
        self.lease.acquire()
        self.path.write_bytes(b"")
        self.lease.owner.write_bytes(b"\xff" * 21)
        other = self.new()
        other.recover()
        self.assertTrue(self.path.samefile(self.lease.pin))
        self.lease.release()
        other.recover()
        other.recover()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.lease.pin.exists())
        self.lease.acquire()
        self.assertEqual(self.lease.token_at_path(), bio.read(self.lease.owner))

    def test_recovery_preserves_foreign_marker_with_reused_pid(self):
        self.crashed_holder()
        pid = self.path.read_bytes()
        self.path.unlink()
        self.path.write_bytes(pid)
        self.lease.recover()
        self.lease.recover()
        self.assertEqual(self.path.read_bytes(), pid)
        self.assertFalse(self.lease.pin.exists())

    def test_erased_pid_and_valid_record_need_pin_and_kernel_lock(self):
        self.crashed_holder()
        self.path.write_bytes(b"\xff" * 4)
        self.lease.recover()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.lease.pin.exists())
        self.assertFalse(self.lease.owner.exists())

    def test_in_place_pid_change_is_not_an_erased_record(self):
        self.crashed_holder()
        pid = str(os.getpid())
        self.path.write_text(pid)
        self.lease.recover()
        self.assertEqual(self.path.read_text(), pid)

    def test_legacy_dead_owner_requires_matching_record(self):
        proc = subprocess.Popen([sys.executable, "-IBc", "pass"])
        proc.wait(timeout=8)
        self.path.write_text(str(proc.pid))
        token = self.lease.token_at_path()
        for changed in ([token[0], token[1] + 1, token[2]], [*token[:2], "0"], [*token[:2], ""]):
            bio.save(self.lease.owner, changed)
            self.lease.recover()
            self.assertEqual(self.lease.token_at_path(), token)
        bio.save(self.lease.owner, token)
        self.lease.recover()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.lease.owner.exists())

    def test_live_legacy_pid_and_untrusted_symlink_preserved(self):
        self.path.write_text(str(os.getpid()))
        bio.save(self.lease.owner, self.lease.token_at_path())
        self.lease.recover()
        self.assertTrue(self.path.exists())
        self.lease.pin.symlink_to(self.path)
        self.lease.recover()
        self.assertTrue(self.lease.pin.is_symlink())
        self.assertEqual(self.path.read_text(), str(os.getpid()))


if __name__ == "__main__":
    unittest.main()
