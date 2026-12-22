"""Board-only Rust UI check. Only the raw IMU read function crosses the test boundary."""

import argparse
import ctypes
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT = Path("/opt/pineacam/apps16")


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


class PrivateIMU:
    # A nonzero starting bias detects accidental replacement instead of residual addition.
    initial = (0.12, -0.07, 0.04)

    def __init__(self, read_raw):
        self.read_raw = read_raw
        self.saved = self.initial
        self.calls = []

    def read_all(self, calibrated, radians):
        check(calibrated and not radians, "Wrong units or calibration mode")
        data = self.read_raw(False, False)  # Uncorrected degrees per second.
        x, y, z = self.saved
        gyro = SimpleNamespace(x=data.gyro.x - x, y=data.gyro.y - y, z=data.gyro.z - z)
        return SimpleNamespace(acc=data.acc, gyro=gyro, mag=data.mag, temp=data.temp)

    def load_calib_gyro(self):
        self.calls.append("read")
        x, y, z = self.saved
        return SimpleNamespace(x=x, y=y, z=z)

    def save_calib_gyro(self, bias):
        check("save" not in self.calls, "Duplicate calibration")
        self.calls.append("save")
        self.saved = bias.x, bias.y, bias.z
        return 0


def verify(read_raw, guard):
    from pinea_runtime import Application
    from imu_adapter import ImuAdapter

    private = PrivateIMU(read_raw)

    class IsolatedAdapter(ImuAdapter):
        def _open(self):
            # Never call the normal SDK constructor or expose a physical calibration API.
            self.sensor = private
            self.sensor.load_calib_gyro()

        def request(self, key, value):
            check(key == "imu_bias" and self.sensor is private, "Unexpected SDK request")
            check(self.start is not None and self.ms - self.start >= 16000, "Premature save")
            check(self.count >= 50, "Not enough stationary samples")
            reply = super().request(key, value)
            check(reply == ("imu_bias", "ok"), "Memory save/readback failed")
            for i in range(3):
                target = private.initial[i] + self.total[i] / self.count
                check(abs(private.saved[i] - target) < 1e-6, "Incorrect calibrated mean")
            return reply

        def read(self):
            sample = super().read()
            if sample is not None:
                check(sample != "unavailable", "IMU not available")
                values = sample.split()
                self.ms = int(values[0])
                if self.start is not None and self.ms - self.start >= 6000:
                    self.count += 1
                    for i in range(3):
                        self.total[i] += float(values[4 + i])
            return sample

    class Page(Application):
        def _paint(self, kind, ptr, n, width, height, dest):
            if kind == 0:
                self.words.add(ctypes.string_at(ptr, n).decode())
            return super()._paint(kind, ptr, n, width, height, dest)

        def expect(self, *words):
            self.words = set()
            check(len(self.frame()) == 640 * 480 * 3 and not self.errors, "Render failed")
            check(self.words.issuperset(words), "Missing expected UI " + ", ".join(words))

    adapter = IsolatedAdapter()
    adapter.ms = adapter.count = 0
    adapter.start = None
    adapter.total = [0.0, 0.0, 0.0]
    with Page("imu_ahrs", adapter=adapter) as page:

        def tap(x, y):
            page.touch(x, y, True)
            page.touch(x, y, False)
            check(not page.result, "Unexpected exit")

        def until(target):
            deadline = time.monotonic() + max(0, target - adapter.ms) / 1000 + 2
            next_guard = 0
            while adapter.ms < target:
                now = time.monotonic()
                if now >= next_guard:
                    guard()
                    next_guard = now + 0.2
                check(now < deadline, "IMU sample timeout")
                page.poll()
                if page.dirty:
                    page.expect()
                time.sleep(0.012)

        until(1)
        display = ("俯仰 X", "横滚 Y", "偏航 Z", "温度", "采样间隔")
        page.expect("设备坐标", *display)
        tap(320, 432)
        page.expect("镜头坐标", *display)
        tap(520, 44)
        page.expect("已暂停")
        tap(520, 44)
        tap(320, 432)
        page.expect("设备坐标", *display)
        tap(570, 430)
        page.expect("要校准陀螺仪吗？")
        page.event(4)
        page.expect("设备坐标")
        tap(570, 430)
        tap(570, 430)
        page.expect("要校准陀螺仪吗？")
        until(adapter.ms + 550)
        tap(570, 430)
        adapter.start = adapter.ms
        page.expect("请将设备放在桌面上")
        until(adapter.start + 6300)
        page.expect("正在校准陀螺仪")
        check(private.calls == ["read"], "Calibration written before collection finished")
        until(adapter.start + 16000)
        page.expect("校准完成")
        check(private.calls == ["read", "read", "save", "read"], "Unexpected calibration calls")
        adapter.start = None
        page.event(4)
        until(adapter.ms + 180)
        page.expect("设备坐标", *display)
        page.event(4)
        check(page.result == "home", "Home navigation failed")
        guard()
        return page.frames, adapter.count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--idle-private", action="store_true", required=True)
    parser.add_argument("--desk", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str((args.desk / "tools").resolve(strict=True)))
    from verify_buddy import maintenance
    from device import state, PENDING, BUSY, DEVICE_OPEN, pressed

    with maintenance(), DEVICE_OPEN() as fd:
        home = state()

        def guard():
            check(
                home.endswith(" home")
                and state() == home
                and not PENDING.exists()
                and not BUSY.exists()
                and not pressed(fd.fileno()),
                "User or device busy",
            )

        guard()
        sys.path[:0] = [str(ROOT / "sdk"), str(ROOT / "imu_ahrs")]
        from maix.ext_dev import imu

        sensor = imu.IMU("default")
        try:
            frames, count = verify(sensor.read_all, guard)
        finally:
            del sensor
    print("PASS imu_ahrs samples", frames, "stationary", count, "memory saves 1, readback OK, home")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
