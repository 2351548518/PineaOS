"""Local preview on MaixCAM2. No physical output without a separate foreground action."""

from pinea_vision import VisionAdapter
from pinea_hal import sensors, models
from pathlib import Path
from itertools import islice
import time

ID = "usb_hand_ctrl"


class SensorAdapter(sensors.GuardedPreview, VisionAdapter):
    sensor_id = ID

    def _setup(self, nn):
        self._detector = nn.HandLandmarks(model=models.model_path("hand_landmarks"))
        self.pressed = False
        self.smooth = None

    def _control(self, value):
        if self.out is not None:
            return "blocked"
        if value in ("full", "half"):
            self.half = value == "half"
            self.smooth = None
            return value
        if value != "on":
            return "blocked"
        self.out = Controller()
        self.until = time.monotonic() + 120
        self.pressed = False
        return "enabled"

    def _process(self, pic):
        hands = self._detector.detect(
            pic, conf_th=0.7, iou_th=0.45, conf_th2=0.8, landmarks_rel=False
        )
        hand = max(hands, key=lambda o: o.w * o.h, default=None)
        if hand is None or len(hand.points) < 47:
            self._dispatch(None)
            self.smooth = None
            self.pressed = False
            return [], "请伸出食指", "掌心朝向镜头"
        pts = hand.points
        # Input coordinates include the first eight palm-box values.
        x, y = pts[32], pts[33]
        if min(x, y, pts[44], pts[45], pts[20], pts[21]) < 0 or x >= 640 or y >= 480:
            self._dispatch(None)
            self.pressed = False
            self.smooth = None
            return [], "手部不完整", "请靠近取景中心"
        gap = (pts[44] - pts[20]) ** 2 + (pts[45] - pts[21]) ** 2
        self.pressed = gap < (40 if self.pressed else 30) ** 2
        a, b = max(0, min(1, (x - 64) / 512)), max(0, min(1, (y - 48) / 336))
        if self.half:
            a = 0.5 + 0.5 * a
        if self.smooth is not None:
            a = 0.7 * a + 0.3 * self.smooth[0]
            b = 0.7 * b + 0.3 * self.smooth[1]
        self.smooth = (a, b)
        u, v = round(a * 32767), round(b * 32767)
        self._dispatch([int(self.pressed), u & 255, u >> 8, v & 255, v >> 8, 0])
        self._detector.draw_hand(pic, hand.class_id, pts, 2, 4, box=False)
        return [hand], "捏合按下" if self.pressed else "移动光标", f"X {a:.0%}   Y {b:.0%}"


class Controller:
    def __init__(self):
        from maix import hid

        self.pad = ID == "usb_hand_ctrl"
        kind = hid.DeviceType.DEVICE_TOUCHPAD if self.pad else hid.DeviceType.DEVICE_KEYBOARD
        self.device = hid.Hid(kind)
        self.last = None

    def update(self, report):
        if report is None:
            if not self.last:
                return
            report = [0, *self.last[1:5], 0] if self.pad else [0] * 8
        if report == self.last:
            return
        self.last = list(report)
        status = self.device.write(report)
        if status is not None and int(status) < 0:
            raise OSError

    def close(self):
        if self.device is None:
            return
        try:
            self.update(None)
        finally:
            d, self.device = self.device, None
            if hasattr(d, "close"):
                d.close()
