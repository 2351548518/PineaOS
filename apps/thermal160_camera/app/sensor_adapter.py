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

ID = "thermal160_camera"
TOF = ID == "tof_camera"
NIGHT = ID == "thermal256_night_vision"
ENHANCED = ID.startswith("thermal256")
SIZE = (160, 120)
MODE_COUNT = 1


class Sensor:
    port = None

    def open(self, size):
        from maix.peripheral import uart

        self.buffer = bytearray()
        self.skip = 10
        path = "/dev/ttyS2"
        if path not in uart.list_devices():
            raise OSError
        self.port = uart.UART(port=path, baudrate=2000000)
        self.port.write(bytes([0x44]))
        time.sleep(0.10)
        self.port.close()
        self.port = uart.UART(port=path, baudrate=4000000)

    def fetch(self, np, now):
        import struct

        block = self.port.read(32768, 1)
        if block:
            self.buffer.extend(bytes(block))
        buf = self.buffer
        frame = None
        # TN160 transmits 30 bytes of telemetry, not just the first three words.
        i = 0
        while len(buf) - i >= 19231:
            i = buf.find(b"\xff", i)
            if i < 0:
                i = len(buf)
                break
            j = i + 19231
            if j > len(buf):
                break
            v, lo, hi = struct.unpack_from(">Hhh", buf, i + 19201)
            missing = 32767 in (lo, hi)
            if (
                v > 16383
                or (not missing and not -1000 <= lo <= hi <= 3200)
                or (j < len(buf) and buf[j] != 255)
            ):
                i += 1
                continue
            if self.skip:
                self.skip -= 1
            else:
                frame = bytes(buf[i + 1 : i + 19201]), lo, hi, missing
            i = j
        if i:
            del buf[:i]
        if frame is None:
            return
        data, lo, hi, missing = frame
        raw = np.frombuffer(data, np.uint8).reshape((120, 160))[::-1, ::-1].copy()
        values = (
            np.full(raw.shape, np.nan, np.float32)
            if missing
            else (lo + np.minimum(raw, 254).astype(np.float32) * ((hi - lo) / 254.0)) / 10.0
        )
        return raw, values

    def close(self):
        _dispose(self.port)
        self.port = None


class SensorAdapter(sensors.SensorScope):
    ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT = ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT

    @staticmethod
    def new_sensor():
        return Sensor()
