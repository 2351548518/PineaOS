"""Local preview on MaixCAM2. No physical output without a separate foreground action."""

from pinea_vision import VisionAdapter
from pinea_hal import sensors, models
from pathlib import Path
from itertools import islice
import time

ID = "usb_pose_mario"


class SensorAdapter(sensors.GuardedPreview, VisionAdapter):
    sensor_id = ID

    def _setup(self, nn):
        self._detector = nn.YOLO11(model=models.model_path("yolo11n_pose"), dual_buff=True)
        self.baseline = None
        self.jumping = False

    def _control(self, value):
        if value != "on" or self.out is not None:
            return "blocked"
        self.out = Controller()
        self.until = time.monotonic() + 120
        self.baseline = None
        return "enabled"

    def _keys(self, p, h):
        if len(p) < 26 or min(*p[10:14], *p[22:26]) < 0:
            return None
        span = abs(p[10] - p[12])
        if span < 20:
            return None
        center = (p[11] + p[13] + p[23] + p[25]) / (4 * h)
        lean = (p[10] + p[12] - p[22] - p[24]) / (2 * span)
        if self.baseline is None:
            self.baseline = center
            self.jumping = False
        keys = []
        if lean > 0.15:
            keys.append((79, "右"))
        elif lean < -0.15:
            keys.append((80, "左"))
        rise = self.baseline - center
        if center > 0.7:
            keys.append((81, "蹲"))
            self.jumping = False
        elif rise > (0.024 if self.jumping else 0.055):
            self.jumping = True
            keys.append((22, "跳"))
        else:
            self.jumping = False
            self.baseline = 0.94 * self.baseline + 0.06 * center
        if 0 <= p[19] < p[11] or 0 <= p[21] < p[13]:
            keys.append((29, "举手"))
        return keys

    def _process(self, pic):
        det = self._detector
        hits = det.detect(pic, conf_th=0.5, iou_th=0.45, keypoint_th=0.5)
        obj = max(hits, key=lambda o: o.w * o.h, default=None)
        keys = self._keys(obj.points, pic.height()) if obj is not None else None
        if keys is None:
            self._dispatch(None)
            self.baseline = None
            return [], "等待站定", "请露出肩膀与髋部"
        codes = [k for k, _ in keys]
        self._dispatch([0, 0] + codes + [0] * (6 - len(codes)))
        det.draw_pose(pic, obj.points, 4, self._image.COLOR_GREEN)
        return [obj], " · ".join(k for _, k in keys) or "站立", "←  →  ↓  S  Z"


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
