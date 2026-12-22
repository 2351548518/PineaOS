"""MaixPy IMU transport. Fusion, timing, calibration and UI are owned by Rust.

The SDK stores gyro bias in degrees per second and read_all(True, False)
already subtracts that bias. The Rust calibration request is a residual.
"""

import math
import time


class ImuAdapter:
    def __init__(self):
        self.sensor = None
        self.next_read = 0
        self._open()

    def _open(self):
        self.close()
        self.next_read = 0
        try:
            from maix.ext_dev import imu

            sensor = imu.IMU("default")
            sensor.load_calib_gyro()
            self.sensor = sensor
        except Exception:
            self.sensor = None

    def read(self):
        now = time.monotonic_ns()
        if now < self.next_read:
            return None
        self.next_read = now + 6_000_000
        if self.sensor is None:
            self.next_read = now + 500_000_000
            return "unavailable"
        try:
            data = self.sensor.read_all(True, False)
            a, g, m = data.acc, data.gyro, data.mag
            # The timestamp is sampled after the hardware transaction.
            return "%d %.7g %.7g %.7g %.7g %.7g %.7g %.7g %.7g %.7g %.4g" % (
                time.monotonic_ns() // 1_000_000,
                a.x,
                a.y,
                a.z,
                g.x,
                g.y,
                g.z,
                m.x,
                m.y,
                m.z,
                data.temp,
            )
        except Exception:
            self.next_read = now + 250_000_000
            return "unavailable"

    def request(self, key, value):
        if key == "imu_open":
            self._open()
            return key, "ok" if self.sensor is not None else "error"
        if key != "imu_bias" or self.sensor is None:
            return key, "error"
        try:
            dx, dy, dz = (float(x) for x in value.split())
            if not all(math.isfinite(x) and abs(x) <= 10 for x in (dx, dy, dz)):
                return key, "error"
            old = self.sensor.load_calib_gyro()
            target = (old.x + dx, old.y + dy, old.z + dz)
            if not all(math.isfinite(x) for x in target):
                return key, "error"
            old.x, old.y, old.z = target
            result = self.sensor.save_calib_gyro(old)
            actual = self.sensor.load_calib_gyro()
            if int(result) == 0 and all(
                abs(a - b) < 1e-4 for a, b in zip(target, (actual.x, actual.y, actual.z))
            ):
                return key, "ok"
        except Exception:
            pass
        return key, "error"

    def close(self):
        self.sensor = None
