"""Host tests. Fake hardware only. No sensor access or persistent user files."""

import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "app"), str(BASE.parents[1] / "frameworks/PineaSDK/app")]
import sensor_adapter as app

import numpy as np


class TestScope(unittest.TestCase):
    def test_simulation(self):
        a = app.SensorAdapter()
        self.addCleanup(a.close)
        with (
            patch.object(app.Sensor, "open", side_effect=AssertionError),
            patch.object(a, "_save", side_effect=AssertionError),
        ):
            self.assertFalse(a.enabled)
            self.assertIsNone(a.read())
            self.assertEqual(a.request("sensor", "sample")[0], "state")
            kind, row = a.read()
            self.assertEqual(kind, "frame")
            self.assertEqual(len(row.split()), 11)
            self.assertIsNone(a.read())
            self.assertEqual(len(a.media("@sensor", 400, 300)[2]), 360000)
            self.assertIsNone(a.media("bad", 400, 300))
            self.assertIsNone(a.request("spot", "-1 9"))
            self.assertEqual(a.request("spot", "500 500")[0], "spot")
            self.assertEqual(a.request("sensor", "save")[0], "note")
            a._save.assert_not_called()
            for _ in range(app.MODE_COUNT):
                a.request("sensor", "mode")
                self.assertEqual(a.read()[0], "frame")
            for _ in range(6):
                a.request("sensor", "palette")
                self.assertEqual(a.read()[0], "frame")
            self.assertEqual(a.colour, 0)
            a.request("freeze", "1")
            self.assertIsNone(a.read())
            a.request("sensor", "close")
            self.assertIsNone(a.media("@sensor", 400, 300))

    def test_disconnect(self):
        a = app.SensorAdapter()
        with patch.object(app, "Sensor") as dev, patch.object(a, "_load_settings"):
            dev.return_value.fetch.return_value = None
            self.assertEqual(a.request("sensor", "connect")[0], "state")
            a.last_ok -= 20
            self.assertEqual(a.read()[0], "sensor_error")
            self.assertFalse(a.enabled)
            dev.return_value.close.assert_called_once()
            dev.return_value.open.side_effect = OSError
            self.assertEqual(a.request("sensor", "connect")[0], "sensor_error")
            self.assertIsNone(a.read())

    def test_protocol(self):
        s = app.Sensor()
        self.addCleanup(s.close)
        s.obj = Mock()
        s.obj.matrix.return_value = [[1]]
        self.assertIsNone(s.fetch(np, 0))
        s.obj.matrix.return_value = np.arange(768).reshape(24, 32)
        self.assertEqual(s.fetch(np, 0)[1][-1, -1], 767)


if __name__ == "__main__":
    unittest.main()
