"""On-demand sensor scope. Sample data never touches hardware or storage."""

from pathlib import Path
import os
import time
import json
import tempfile
import math

from pinea_hal import sensors

Pins, I2C, SPI = sensors.Pins, sensors.I2C, sensors.SPI
_dispose = sensors._dispose

ID = "thermal256_night_vision"
TOF = ID == "tof_camera"
NIGHT = ID == "thermal256_night_vision"
ENHANCED = ID.startswith("thermal256")
SIZE = (256, 192)
MODE_COUNT = 4


class Sensor(Pins):
    bus = spi = None
    # Poll the three setup stages between events. No blocking eight-second delay.
    startup = (
        (bytes.fromhex("1d 00 0f 02 00 00 00 00 08 00"), 1.0),
        (bytes.fromhex("1d 00 0f c1 00 00 00 00 08 00 00 00 01 00 00 c0 19 08"), 5.0),
        (bytes.fromhex("1d 00 0a 01 00 00 00 00 00 00"), 2.0),
    )

    def open(self, size):
        from maix import i2c, spi

        self.apply(I2C + SPI)
        self.bus = i2c.I2C(7, i2c.Mode.MASTER)
        self.spi = spi.SPI(2, spi.Mode.MASTER, 30000000, 1, 1, hw_cs=1)
        self.cmd = bytes([0xAA]) + bytes(4095)
        self.more = bytes([0x55]) + bytes(4095)
        self.step = self.deadline = 0

    def _read(self, cmd):
        data = self.spi.write_read(cmd, 4096)
        if not data or len(data) != 4096:
            raise OSError
        return bytes(data)

    def fetch(self, np, now):
        if now < self.deadline:
            return
        if self.step < len(self.startup):
            message, delay = self.startup[self.step]
            result = self.bus.writeto(0x3C, message)
            if result is not None and int(result) < 0:
                raise OSError
            self.step += 1
            self.deadline = now + delay
            return
        first = self._read(self.cmd)
        if first[480] != 1:
            return
        size = 256 * 192 * 2
        buf = bytearray(size)
        buf[:3584] = first[512:]
        for start in range(3584, size, 4096):
            block = self._read(self.more)
            buf[start : start + 4096] = block[: size - start]
        self._read(self.more)
        raw = np.frombuffer(buf, dtype="<u2").reshape(192, 256)
        return raw, raw.astype(np.float32) * (1.0 / 64) - 273.15

    def close(self):
        if self.bus is not None and getattr(self, "step", 0) >= 2:
            try:
                self.bus.writeto(0x3C, self.startup[0][0])
            except Exception:
                pass
        _dispose(self.spi)
        _dispose(self.bus)
        self.spi = self.bus = None
        super().close()


class SensorAdapter(sensors.SensorScope):
    ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT = ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT

    @staticmethod
    def new_sensor():
        return Sensor()
