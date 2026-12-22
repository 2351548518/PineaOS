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
        s.size = 50
        s.obj.matrix.return_value = np.array([[0, 500], [750, 751]])
        self.assertIsNone(s.fetch(np, 0))
        s.obj.matrix.return_value = np.full((50, 50), 500, dtype=np.uint16)
        s.obj.matrix.return_value[0, :3] = [0, 750, 751]
        _, arr = s.fetch(np, 0)
        self.assertTrue(np.isnan(arr[-1, -1]))
        self.assertEqual(arr[-1, -2], 750)
        self.assertTrue(np.isnan(arr[-1, -3]))

    def test_resolution_and_fusion(self):
        a = app.SensorAdapter()
        self.addCleanup(a.close)
        a.request("sensor", "sample")
        for n in [100, 25, 50, 100]:
            a.request("sensor", "resolution")
            self.assertEqual(a.read()[0], "frame")
            self.assertEqual(a.values.shape, (n, n))
        a.request("sensor", "mode")
        self.assertEqual(a.read()[0], "frame")
        self.assertEqual(a.values.shape, (50, 50))


if __name__ == "__main__":
    unittest.main()
