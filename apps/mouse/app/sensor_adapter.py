"""The pointer is inactive until the explicit on request."""

import time


class SensorAdapter:
    def __init__(self):
        self.device = None
        self.button = 0
        self.deadline = 0.0

    def _emit(self, x=0, y=0, wheel=0):
        if not self.device:
            raise OSError
        result = self.device.write([self.button, x, y, wheel])
        if result is not None and int(result) < 0:
            raise OSError

    def close(self):
        if self.device is not None:
            # Always retry a neutral report if the preceding release failed.
            self.button = 0
            try:
                self._emit()
            except Exception:
                pass
            obj, self.device = self.device, None
            if hasattr(obj, "close"):
                try:
                    obj.close()
                except Exception:
                    pass
        self.deadline = 0.0

    def read(self):
        if self.device is not None and time.monotonic() >= self.deadline:
            self.close()
            return "pointer", "timeout"

    def request(self, key, value):
        if key != "pointer":
            return
        try:
            if value == "off":
                self.close()
                return "pointer", "off"
            if value == "on":
                from maix import hid

                self.close()
                self.device = hid.Hid(hid.DeviceType.DEVICE_MOUSE)
            else:
                if self.device is None:
                    return "pointer", "off"
                event = self.read()
                if event:
                    return event
                parts = value.split()
                if value in ("hold", "release"):
                    self.button = int(value == "hold")
                    self._emit()
                elif value in ("left", "right"):
                    if self.button:
                        return
                    self.button = 1 if value == "left" else 2
                    self._emit()
                    self.button = 0
                    self._emit()
                elif parts[0] == "move" and len(parts) == 3:
                    x, y = map(int, parts[1:])
                    if max(abs(x), abs(y)) > 127:
                        raise ValueError
                    self._emit(x, y)
                elif parts[0] == "wheel" and len(parts) == 2 and abs(int(parts[1])) <= 8:
                    self._emit(wheel=int(parts[1]))
                else:
                    raise ValueError
            self.deadline = time.monotonic() + 120.0
            if value == "on":
                return "pointer", "on"
        except Exception:
            self.close()
            return "pointer", "error"
