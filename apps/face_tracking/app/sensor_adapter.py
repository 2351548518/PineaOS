"""Local preview on MaixCAM2. No physical output without a separate foreground action."""

from pinea_vision import VisionAdapter
from pinea_hal import sensors, models
from pathlib import Path
from itertools import islice
import time

ID = "face_tracking"


class SensorAdapter(sensors.GuardedPreview, VisionAdapter):
    sensor_id = ID

    def _setup(self, nn):
        self._detector = nn.YOLO11(model=models.model_path("yolo11s_face"), dual_buff=False)

    def _control(self, value):
        if value != "on" or self.out is not None:
            return "blocked"
        self.out = Gimbal()
        self.until = time.monotonic() + 45
        return "enabled"

    def _process(self, pic):
        hits = list(islice(self._detector.detect(pic, conf_th=0.4, iou_th=0.45), 16))
        if not hits:
            self._dispatch(None)
            return hits, "寻找目标", "暂停移动"
        f = max(hits, key=lambda o: o.w * o.h)
        x = (f.x + f.w * 0.5) / pic.width() * 2 - 1
        y = (f.y + f.h * 0.5) / pic.height() * 2 - 1
        self._dispatch((x, y))
        desc = (
            "已居中"
            if max(abs(x), abs(y)) < 0.08
            else (
                ("向右" if x > 0 else "向左") if abs(x) > abs(y) else ("向下" if y > 0 else "向上")
            )
        )
        return [f], desc, f"偏差 {x:+.2f}  {y:+.2f}"


class Gimbal:
    """MaixCAM2 B2/B3 PWM, bounded slew, dead band and stopping on loss."""

    def __init__(self):
        from maix import pinmap, pwm

        self.pinmap = pinmap
        self.channels = []
        self.previous = []
        self.center = [50.0, 80.0]
        self.last = time.monotonic()
        self.stable = 0
        self.prev_error = [0.0, 0.0]
        pins = []
        for pin in ("B2", "B3"):
            f = next(
                (
                    v
                    for v in pinmap.get_pin_functions(pin)
                    if v.startswith("PWM") and v[3:].isdigit()
                ),
                None,
            )
            prior = pinmap.get_pin_function(pin)
            if not f or not prior or prior.startswith("PWM"):
                raise ValueError
            pins.append((pin, prior, f))
        try:
            for pin, prior, fn in pins:
                if int(pinmap.set_pin_function(pin, fn)) != 0:
                    raise OSError
                self.previous.append((pin, prior))
                self.channels.append(pwm.PWM(int(fn[3:]), 50))
            self._drive()
            for channel in self.channels:
                channel.enable()
        except Exception:
            self.close()
            raise

    def _drive(self):
        self.channels[0].duty(2.5 + 0.1 * self.center[0])
        self.channels[1].duty(3.5 + 0.06 * self.center[1])

    def update(self, offset):
        now = time.monotonic()
        dt = min(0.08, max(0.005, now - self.last))
        self.last = now
        if offset is None:
            self.stable = 0
            self.prev_error = [0.0, 0.0]
            return
        self.stable += 1
        if self.stable < 3:
            return
        for i, x in enumerate(offset):
            err = 0.0 if abs(x) < 0.08 else x * (-10 if i == 0 else 10)
            delta = 0.3 * err + 0.0018 * (err - self.prev_error[i]) / dt
            self.prev_error[i] = err
            self.center[i] = min(
                95.0, max(5.0, self.center[i] + max(-dt * 26, min(dt * 26, delta)))
            )
        self._drive()

    def close(self):
        for ch in self.channels:
            try:
                ch.disable()
            except Exception:
                pass
        self.channels.clear()
        for pin, fn in reversed(self.previous):
            try:
                self.pinmap.set_pin_function(pin, fn)
            except Exception:
                pass
        self.previous.clear()
