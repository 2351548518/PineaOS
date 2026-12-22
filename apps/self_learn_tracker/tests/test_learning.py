"""Unit checks never call a real camera or write any data."""

from pathlib import Path
from unittest import TestCase, main
from unittest.mock import Mock
from types import SimpleNamespace
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT.parents[1] / "frameworks/PineaSDK/app")]
from learning_adapter import LearningAdapter


class TrackerTest(TestCase):
    def setUp(self):
        self.t = LearningAdapter()
        self.t._frame = object()
        self.t._camera = Mock()
        self.t._detector = Mock()
        self.addCleanup(self.t.close)

    def test_bounds(self):
        for s in ("1 1 2 2", "-1 0 128 88", "530 280 120 250"):
            self.t.request("select", s)
        self.t._detector.init.assert_not_called()

    def test_drag(self):
        self.t.request("freeze", "1")
        self.assertIsNone(self.t.read())
        saved = self.t._frame
        self.t.request("select", "18 30 44 63")
        self.t._detector.init.assert_called_once_with(saved, 18, 30, 44, 63)
        self.t._detector.track.return_value = SimpleNamespace(x=1, y=2, w=35, h=38, score=0.73)
        self.assertEqual(self.t.read(), ("frame", "1 2 35 38 730"))
        self.t.request("reset", "")
        self.assertEqual(self.t.read(), ("frame", ""))

    def test_failure(self):
        self.t._detector.init.side_effect = ValueError("hidden")
        self.assertEqual(self.t.request("select", "9 10 88 88"), ("vision", "error"))
        self.assertIsNone(self.t._camera)
        self.assertNotIn("hidden", repr(self.t.error))


if __name__ == "__main__":
    main()
