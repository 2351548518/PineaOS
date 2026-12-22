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
        s.bus = Mock(writeto=Mock(return_value=10))
        s.spi = Mock()
        s.step = s.deadline = 0
        s.cmd = b"\xaa"
        s.more = b"\x55"
        for n in [0, 0.1, 1, 5, 6, 7]:
            self.assertIsNone(s.fetch(np, n))
        self.assertEqual(s.bus.writeto.call_count, 3)
        s.spi.write_read.assert_not_called()
        packet = bytearray(4096)
        packet[480] = 1
        packet[512:514] = (300 * 64).to_bytes(2, "little")
        s.spi.write_read.return_value = packet
        raw, deg = s.fetch(np, 8)
        self.assertEqual(raw.shape, (192, 256))
        self.assertAlmostEqual(deg[0, 0], 26.85, places=3)
        self.assertEqual(s.spi.write_read.call_count, 26)
        s.spi.write_read.return_value = b""
        with self.assertRaises(OSError):
            s.fetch(np, 9)


if __name__ == "__main__":
    unittest.main()
