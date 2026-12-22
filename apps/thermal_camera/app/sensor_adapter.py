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

ID = "thermal_camera"
TOF = ID == "tof_camera"
NIGHT = ID == "thermal256_night_vision"
ENHANCED = ID.startswith("thermal256")
SIZE = (32, 24)
MODE_COUNT = 2


class Sensor(Pins):
    obj = None

    def open(self, size):
        from maix.ext_dev import mlx90640

        self.apply(I2C)
        self.obj = mlx90640.MLX90640Celsius(7)

    def fetch(self, np, now):
        data = np.array(self.obj.matrix(), dtype=np.float32)
        if data.shape != (24, 32):
            return
        data[~np.isfinite(data)] = np.nan
        return data, data

    def close(self):
        _dispose(self.obj)
        self.obj = None
        super().close()


class SensorAdapter(sensors.SensorScope):
    ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT = ID, TOF, NIGHT, ENHANCED, SIZE, MODE_COUNT

    @staticmethod
    def new_sensor():
        return Sensor()
