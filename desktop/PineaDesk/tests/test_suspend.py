"""Lifecycle checks with no devices or process launching."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time, sys, os
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from session import Session, Standby
import session, main


class Suspend(unittest.TestCase):
    def setUp(self):
        self.s = Session("minicpm_go")
        self.s.frames = 7
        self.s.sock = Mock()
        self.s.proc = Mock()
        self.s.proc.poll.return_value = None
        self.s.sock.recv.return_value = b'P'
        self.pool = Standby()
        self.pool.memory = lambda: 250

    def park(self):
        with patch("session.select.select", return_value=([self.s.sock], [], [])):
            self.assertFalse(self.s.step(None, None))
        self.s.sock.sendall.assert_not_called()
        with self.s:
            self.pool.park(self.s)

    def test_resumes_same_instance(self):
        self.park()
        with patch("session.verified", return_value=True):
            self.pool.maintain()
            self.assertIs(self.pool.take("minicpm_go"), self.s)
            self.s.sock.sendall.assert_called_once_with(b'K')
            self.assertTrue(self.s.resumed)
            self.assertFalse(self.s.parked)
            self.assertEqual(self.s.frames, 0)
            self.assertIsNone(self.pool.paused)
            self.assertIsNone(self.pool.spare)

    def test_switch_allowed(self):
        self.park()
        self.assertEqual(self.pool.take("benchmark").app_id, "benchmark")
        self.assertIs(self.pool.paused, self.s)

    def test_expired(self):
        self.park()
        with patch.object(self.s, "close") as close:
            self.pool.expires = time.monotonic() - 1
            self.pool.maintain()
            close.assert_called_once()
        self.assertIsNone(self.pool.paused)

    def test_low_memory(self):
        self.park()
        with patch.object(self.s, "close") as close:
            self.pool.memory = lambda: 120
            self.pool.maintain(enabled=False)
            close.assert_called_once()
        self.assertIsNone(self.pool.paused)

    def test_changed_eligibility(self):
        self.park()
        with patch.object(self.s, "close") as close, patch("session.verified", return_value=False):
            self.assertIsNot(self.pool.take("minicpm_go"), self.s)
            close.assert_called_once()

    def test_not_general_freeze(self):
        self.s.app_id = "benchmark"
        with patch("session.select.select", return_value=([self.s.sock], [], [])):
            with self.assertRaises(ValueError):
                self.s.step(None, None)

    def test_advisory_only(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            path = base / "native"
            path.mkdir()
            (path / "native").write_bytes(b"foo")
            with (
                patch.object(main.Standby, "memory", return_value=230),
                patch.object(os, "posix_fadvise", create=True) as advice,
            ):
                self.assertEqual(main.read_ahead("../native", base), 0)
                self.assertEqual(main.read_ahead("@stock", base), 0)
                if (
                    hasattr(os, "geteuid")
                    and os.geteuid() == 0
                    and hasattr(os, "POSIX_FADV_WILLNEED")
                ):
                    self.assertEqual(main.read_ahead("native", base), 3)
                    advice.assert_called_once()
                self.assertEqual((path / "native").read_bytes(), b"foo")


if __name__ == "__main__":
    unittest.main()
