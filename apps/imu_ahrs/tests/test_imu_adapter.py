"""Transport tests with a fake Maix sensor. Never touch the real IMU or calibration store."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from imu_adapter import ImuAdapter


class IMU:
    def __init__(self):
        self.samples = 0
        self.saved = (1.0, 0.5, -3.0)
        self.writes = 0

    def load_calib_gyro(self):
        x, y, z = self.saved
        return SimpleNamespace(x=x, y=y, z=z)

    def read_all(self, calibrated, radians):
        if not calibrated or radians:
            raise AssertionError("Expected bias-corrected degrees/s")
        self.samples += 1
        return SimpleNamespace(
            acc=SimpleNamespace(x=0.0, y=0.0, z=1.0),
            gyro=SimpleNamespace(x=1.0, y=2.0, z=3.0),
            mag=SimpleNamespace(x=0.0, y=0.0, z=0.0),
            temp=23.5,
        )

    def save_calib_gyro(self, bias):
        self.writes += 1
        self.saved = (bias.x, bias.y, bias.z)
        return 0


class AdapterCheck(unittest.TestCase):
    def setUp(self):
        self.sensor = IMU()
        factory = SimpleNamespace(IMU=lambda name: self.sensor)
        fake = patch.dict(sys.modules, {"maix.ext_dev": SimpleNamespace(imu=factory)})
        fake.start()
        self.addCleanup(fake.stop)
        self.adapter = ImuAdapter()
        self.addCleanup(self.adapter.close)

    def test_read_has_timing_and_no_side_effects(self):
        with patch("imu_adapter.time.monotonic_ns", return_value=60_000_000):
            self.assertEqual(self.adapter.read(), "60 0 0 1 1 2 3 0 0 0 23.5")
            self.assertIsNone(self.adapter.read())
        self.assertEqual(self.sensor.samples, 1)
        self.assertEqual(self.sensor.writes, 0)

    def test_open_error_and_recovery(self):
        self.adapter.close()
        self.assertEqual(self.adapter.read(), "unavailable")
        self.assertEqual(self.adapter.request("imu_open", ""), ("imu_open", "ok"))
        self.assertIs(self.adapter.sensor, self.sensor)
        self.assertEqual(self.sensor.writes, 0)

    def test_rejects_malformed_or_out_of_range(self):
        for text in ("NaN 0 0", "0 inf 0", "0 0 0 0", "0 -12 1", "1"):
            self.assertEqual(self.adapter.request("imu_bias", text), ("imu_bias", "error"))
        self.assertEqual(self.adapter.request("unexpected", "0 0 0"), ("unexpected", "error"))
        self.assertEqual(self.sensor.writes, 0)

    def test_residual_is_added_once_and_verified(self):
        self.assertEqual(self.adapter.request("imu_bias", "-0.25 0.5 1"), ("imu_bias", "ok"))
        self.assertEqual(self.sensor.writes, 1)
        self.assertEqual(self.sensor.saved, (0.75, 1.0, -2.0))
        with patch.object(self.sensor, "save_calib_gyro", return_value=0):
            self.assertEqual(self.adapter.request("imu_bias", "1 1 1"), ("imu_bias", "error"))


if __name__ == "__main__":
    unittest.main()
