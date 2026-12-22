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

ID = "tof_camera"
TOF = ID == "tof_camera"
NIGHT = ID == "thermal256_night_vision"
ENHANCED = ID.startswith("thermal256")
SIZE = (50, 50)
MODE_COUNT = 2


class Sensor(Pins):
    obj = None

    def open(self, size):
        self.apply(SPI)
        self.resize(size)

    def resize(self, size):
        from maix.ext_dev import tof100

        if size not in (25, 50, 100):
            raise ValueError
        _dispose(self.obj)
        self.obj = None
        self.size = size
        resolution = getattr(tof100.Resolution, f"RES_{size}x{size}")
        self.obj = tof100.Tof100(2, resolution, dis_min=40, dis_max=750)

    def fetch(self, np, now):
        data = np.asarray(self.obj.matrix(), dtype=np.int32)
        if data.shape != (self.size, self.size):
            return
        raw = np.ascontiguousarray(data[::-1, ::-1])
        values = raw.astype(np.float32)
        values[(raw < 40) | (raw > 750)] = np.nan
        return raw, values

    def close(self):
        _dispose(self.obj)
        self.obj = None
        super().close()


class SensorAdapter(sensors.SensorScope):
    ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT = ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT

    @staticmethod
    def new_sensor():
        return Sensor()
