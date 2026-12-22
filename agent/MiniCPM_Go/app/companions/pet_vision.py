"""Local MaixCAM2 pet games. The foreground owner supplies RGB888 frames."""

import math
import time

MODES = {"hand": "手势玩伴", "face": "表情互动", "pose": "姿势挑战", "smile": "笑脸挑战"}
from pinea_models import COMPANION, model_path

MODELS = {k: COMPANION[k] for k in MODES}
# The second field is a sprite() pose. Neither text nor score implies identity.
_EVENTS = {
    "palm": ("和你击掌", "play"),
    "wave": ("挥手打招呼", "wake"),
    "victory": ("一起比耶", "joy"),
    "fist": ("碰个拳头", "done"),
    "thumb": ("收到点赞", "joy"),
    "point": ("跟着指尖", "play"),
    "ok": ("收到 OK", "done"),
    "blink": ("一起眨眼", "nap"),
    "near": ("贴贴", "wake"),
    "tilt": ("一起歪头", "play"),
    "mouth": ("张嘴吃松子", "eat"),
    "smile": ("笑脸合拍", "joy"),
    "raise": ("单手问好", "wake"),
    "both": ("双手举高", "joy"),
    "spread": ("小飞机起飞", "play"),
    "heart": ("头顶比心", "joy"),
    "cross": ("交叉抱抱", "done"),
}
_HINTS = {
    "hand": ("摊掌、握拳或比耶", "摊掌左右挥一挥", "试试点赞和 OK", "伸出食指带我玩"),
    "face": ("眨眨眼或歪歪头", "试试微笑或张嘴", "靠近镜头贴贴"),
    "smile": ("面向镜头笑一笑",),
}
_FIND = {
    "hand": "把手掌放进画面",
    "face": "正脸看向镜头",
    "pose": "让肩膀和双手入镜",
    "smile": "正脸看向镜头",
}
_CHALLENGE = (
    ("raise", "举起一只手"),
    ("both", "双手举高"),
    ("spread", "双臂平举"),
    ("heart", "头顶比心"),
    ("cross", "双臂交叉"),
)
_FACE_IDX = (33, 133, 160, 144, 158, 153, 362, 263, 385, 380, 387, 373, 61, 291, 13, 14)
_W, _H = 640, 480
_PARTIAL_HAND = object()


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _mid(a, b):
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _xy(data, offset):
    x, y = data[offset], data[offset + 1]
    # Some firmware versions mark invisible joints with (-1,-1), some with (0,0).
    if 0 <= x < _W and 0 <= y < _H and (x or y):
        return [int(x), int(y)]


def _desktop_joints(data):
    """Use a small crop margin, but never guess missing or invalid joints."""
    points = []
    inside = 0
    left, top, right, bottom = _W, _H, 0, 0
    for offset in range(8, min(len(data) - 1, 71), 3):
        x, y = data[offset], data[offset + 1]
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        if 0 <= x < _W and 0 <= y < _H and (x or y):
            x, y = int(x), int(y)
            points.append([x, y])
            inside += 1
            if x < left:
                left = x
            if x > right:
                right = x
            if y < top:
                top = y
            if y > bottom:
                bottom = y
        elif (x, y) != (-1, -1) and -16 <= x < _W + 16 and -16 <= y < _H + 16:
            # The SDK can extrapolate a fingertip just past the frame edge.
            # Do not treat (0,0) or (-1,-1) missing-point markers as fingers.
            if x or y:
                points.append([min(_W - 1, max(0, int(x))), min(_H - 1, max(0, int(y)))])
    if inside < 5 or max(right - left, bottom - top) < 10:
        return None
    if len(data) < 71 or len(points) != 21 or inside < 17:
        return _PARTIAL_HAND
    return points


def _rect(obj):
    x, y = max(0, int(obj.x)), max(0, int(obj.y))
    w = min(_W, int(obj.x + obj.w)) - x
    h = min(_H, int(obj.y + obj.h)) - y
    if w > 8 and h > 8:
        return [x, y, w, h]


def _hand_shape(p):
    """Use finger extension relative to the wrist, independent of handedness."""
    span = max(_dist(p[0], p[9]), _dist(p[5], p[17]))
    if span < 18:
        return None, span
    extended = []
    for i in (5, 9, 13, 17):
        knuckle, joint, tip = p[i], p[i + 1], p[i + 3]
        straight = _dist(knuckle, tip) > 0.81 * (_dist(knuckle, joint) + _dist(joint, tip))
        extended.append(straight and _dist(p[0], tip) > _dist(p[0], joint) + 0.13 * span)
    if all(extended[1:]) and _dist(p[4], p[8]) < 0.28 * span:
        return "ok", span
    if all(extended):
        return "palm", span
    if extended == [True, True, False, False] and _dist(p[8], p[12]) > 0.21 * span:
        return "victory", span
    if extended == [True, False, False, False]:
        return "point", span
    if not any(extended):
        if (
            p[4][1] < p[3][1] - 0.10 * span
            and p[4][1] < min(p[i][1] for i in (8, 12, 16, 20)) - 0.24 * span
            and _dist(p[4], p[5]) > 0.50 * span
        ):
            return "thumb", span
        if max(_dist(p[i], p[i - 3]) for i in (8, 12, 16, 20)) < 0.90 * span:
            return "fist", span
    return None, span


def _pose_shape(p):
    if not all(p[i] for i in (5, 6, 9, 10)):
        return None
    a, b, left, right = p[5], p[6], p[9], p[10]
    span = abs(b[0] - a[0])
    if span < 28 or abs(b[1] - a[1]) > 0.55 * span:
        return None
    direction = 1 if b[0] > a[0] else -1
    high = [pt[1] < shoulder[1] - 0.42 * span for pt, shoulder in ((left, a), (right, b))]
    if all(high):
        if (
            _dist(left, right) < 0.55 * span
            and abs(_mid(left, right)[0] - _mid(a, b)[0]) < 0.36 * span
            and max(left[1], right[1]) < min(a[1], b[1]) - 0.66 * span
        ):
            return "heart"
        return "both"
    if any(high):
        return "raise"
    if (
        (a[0] - left[0]) * direction > 0.50 * span
        and (right[0] - b[0]) * direction > 0.50 * span
        and max(abs(left[1] - a[1]), abs(right[1] - b[1])) < 0.32 * span
    ):
        return "spread"
    if (
        (left[0] - right[0]) * direction > 0.15 * span
        and abs(left[1] - right[1]) < 0.50 * span
        and max(left[1] - a[1], right[1] - b[1]) < 0.85 * span
    ):
        return "cross"


def _eyes(p, ids):
    a, b, t1, b1, t2, b2 = (p[i] for i in ids)
    return (_dist(t1, b1) + _dist(t2, b2)) / (2 * max(1, _dist(a, b)))


class _DesktopWave:
    """One short lateral trajectory. Only scalar positions survive a frame."""

    __slots__ = ("side", "span", "axis", "last", "start", "opened", "motion", "low", "high", "sign")

    def __init__(self, p, side, span, now):
        self.side, self.span = side, span
        dx, dy = p[9][0] - p[0][0], p[9][1] - p[0][1]
        length = math.hypot(dx, dy)
        self.axis = (-dy / length, dx / length) if length else (1, 0)
        self.start = self.opened = now
        self.motion = -math.inf
        self.low = self.high = self.last = self.position(p)
        self.sign = 0

    def position(self, p):
        # Project both knuckles and fingertips onto an axis fixed at the
        # first open palm. A wrist rotation also counts in a tilted frame.
        a, b = self.axis
        return sum(a * p[i][0] + b * p[i][1] for i in (5, 8, 12, 16, 17, 20)) / 6

    def track(self, p, side, span, shape, now):
        """True on reversal, False while tracking, None for discontinuity."""
        if (
            side != self.side
            or now - self.opened > 0.22
            or now - self.start > 1.4
            or not 0.65 * self.span < span < 1.55 * self.span
        ):
            return None
        if shape == "palm":
            self.opened = now
        else:
            # Finger classification can flicker during motion. A single curled
            # finger can still locate the turn, but cannot finish a wave.
            if shape is not None or now - self.opened > 0.12:
                return False
            if (
                sum(
                    _dist(p[0], p[i + 3]) > _dist(p[0], p[i + 1]) + 0.10 * span
                    for i in (5, 9, 13, 17)
                )
                < 3
            ):
                return False
        x = self.position(p)
        if abs(x - self.last) > max(112, 1.8 * self.span):
            return None
        self.last = x
        threshold = max(19, 0.34 * self.span)
        if not self.sign:
            # The hand may enter halfway through a stroke. Track both extrema.
            self.low, self.high = min(self.low, x), max(self.high, x)
            if self.high - self.low >= threshold:
                self.sign = 1 if x == self.high else -1
                self.motion = now
            return False
        edge = self.high if self.sign > 0 else self.low
        delta = (x - edge) * self.sign
        if delta > 0:
            if delta > 0.08 * self.span:
                self.motion = now
            self.low, self.high = min(self.low, x), max(self.high, x)
        # At 20 Hz a quick out-and-back can occupy just three frames (100 ms).
        return shape == "palm" and delta <= -threshold and now - self.start >= 0.07


class Engine:
    """One local inference chain. Does not open cameras, keep frames or persist data."""

    def __init__(self, mode, model=None, *, clock=time.monotonic, responsive=False):
        if mode not in MODELS or (model is not None and model not in MODELS[mode]):
            raise ValueError("不支持的互动模式或模型")
        from maix import nn, image

        self.mode, self.model = mode, model or MODELS[mode][0]
        self._responsive = mode == "hand" and responsive
        self._clock, self._format = clock, image.Format
        self._target = 0
        self._last_reward = -math.inf
        self._prev_time = None
        self._reset()
        self._detector = self._landmarks = self._classifier = None
        path = model_path(self.model)
        try:
            if mode == "hand":
                self._detector = nn.HandLandmarks(model=path)
            else:
                detector = nn.YOLO11 if self.model.startswith("yolo11") else nn.YOLOv8
                self._detector = detector(model=path, dual_buff=False)
                if mode == "face":
                    self._landmarks = nn.FaceLandmarks(model=model_path("face_landmarks"))
                elif mode == "smile":
                    # Maix's alignment helper with an empty path loads no landmark model.
                    self._landmarks = nn.FaceLandmarks(model="")
                    self._classifier = nn.Classifier(
                        model=model_path("face_emotion"), dual_buff=False
                    )
        except Exception:
            self.close()
            raise

    def _reset(self):
        self._candidate = self._latched = self._last_box = None
        self._since = self._seen = -math.inf
        self._wave = self._eye_closed = None
        self._eye_open = False
        self._eye_peak = 0.24
        self._held = None
        self._hold_until = -math.inf

    def close(self):
        # MaixPy releases native models when their last reference goes away.
        self._classifier = self._landmarks = self._detector = None
        self._reset()

    def _hand(self, obj, now, single, ambient=False):
        data = getattr(obj, "points", ())
        if self._responsive:
            p = _desktop_joints(data)
            if p is None or p is _PARTIAL_HAND:
                return p
        else:
            if len(data) < 71:
                return None
            p = [_xy(data, 8 + 3 * i) for i in range(21)]
            if not all(p):
                return None
        if ambient:
            # The companion tracks the scalar wave state, never a hand overlay.
            box = None
        else:
            xs, ys = zip(*p)
            box = [min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1]
        shape, span = _hand_shape(p)
        if self._responsive:
            if not single:
                self._wave = None
            else:
                result = self._wave.track(p, obj.class_id, span, shape, now) if self._wave else None
                if result is None:
                    self._wave = (
                        _DesktopWave(p, obj.class_id, span, now) if shape == "palm" else None
                    )
                elif result:
                    shape, self._wave = "wave", None
            return shape, box, p
        if shape != "palm" or not single:
            self._wave = None
        else:
            # Require an out-and-back movement. A single sweep is not a wave.
            x = (p[0][0] + p[5][0] + p[17][0]) / 3
            side = obj.class_id
            if self._wave is None or side != self._side or now - self._wave[0] > 1.5:
                self._wave = (now, x, 0, span)
                self._side = side
            start, edge, sign, previous = self._wave
            threshold = max(32, 0.53 * span)
            if not 0.60 * previous < span < 1.65 * previous:
                self._wave = None
            elif sign == 0 and abs(x - edge) >= threshold:
                self._wave = (start, x, 1 if x > edge else -1, span)
            elif sign and (x - edge) * sign > 0:
                self._wave = (start, x, sign, span)
            elif sign and (edge - x) * sign >= threshold and now - start >= 0.14:
                shape = "wave"
                self._wave = None
        return shape, box, p

    def _face(self, img, obj, box, now):
        anchors = obj.points
        if len(anchors) < 10:
            return None
        coarse = [_xy(anchors, i) for i in range(0, 10, 2)]
        if not all(coarse):
            return None
        args = (img, obj.x, obj.y, obj.w, obj.h, anchors)
        if self.mode == "smile":
            clf = self._classifier
            crop = self._landmarks.crop_image(*args, clf.input_width(), clf.input_height(), 0.9)
            if crop is None:
                return None
            top = clf.classify(crop.to_format(self._format.FMT_GRAYSCALE), softmax=True)
            hit = bool(top and top[0][1] >= 0.70 and clf.labels[top[0][0]] == "happy")
            return ("smile" if hit else None), box, coarse
        crop = self._landmarks.crop_image(*args)
        if crop is None:
            return None
        res = self._landmarks.detect(crop, 0.5, True, False)
        if not res or not res.valid:
            return None
        raw = res.points
        if len(raw) < 2 * (max(_FACE_IDX) + 1):
            return None
        p = {i: _xy(raw, i * 2) for i in _FACE_IDX}
        if not all(p.values()):
            return None
        a, b = _mid(p[33], p[133]), _mid(p[362], p[263])
        d = _dist(a, b)
        if d < 26 or min(_dist(p[33], p[133]), _dist(p[362], p[263])) < 8:
            return None
        left, right = _eyes(p, _FACE_IDX[:6]), _eyes(p, _FACE_IDX[6:12])
        shape = None
        if min(left, right) > max(0.16, 0.68 * self._eye_peak):
            if self._eye_closed is not None and now - self._eye_closed <= 0.70:
                shape = "blink"
            self._eye_closed, self._eye_open = None, True
            self._eye_peak = min(0.42, max(0.22, self._eye_peak * 0.987, min(left, right)))
        elif max(left, right) < min(0.16, 0.55 * self._eye_peak) and self._eye_open:
            self._eye_open, self._eye_closed = False, now
        mouth = _dist(p[61], p[291])
        # Project corner lift onto the normal to the eye line to allow head roll.
        lip, corner = _mid(p[13], p[14]), _mid(p[61], p[291])
        lift = ((lip[1] - corner[1]) * (b[0] - a[0]) - (lip[0] - corner[0]) * (b[1] - a[1])) / d
        if b[0] < a[0]:
            lift = -lift
        if not shape:
            if abs(a[1] - b[1]) > 0.32 * d:
                shape = "tilt"
            elif mouth > 0.35 * d and _dist(p[13], p[14]) > 0.38 * mouth:
                shape = "mouth"
            elif mouth > 0.79 * d and lift > 0.045 * d:
                shape = "smile"
            elif box[2] >= 0.44 * _W:
                shape = "near"
        return shape, box, list(p.values())

    def _observe(self, img, now, ambient=False):
        if self.mode == "hand":
            if self._responsive:
                objs = self._detector.detect(
                    img, conf_th=0.48, iou_th=0.45, conf_th2=0.55, landmarks_rel=False
                )
                # A cropped second hand should not hide a complete hand.
                # Multiple detections still disable wave tracking.
                count = len(objs)
                if not count:
                    return None
                if count > 1:
                    self._wave = None
                    objs = sorted(objs, key=lambda o: o.score, reverse=True)
                partial = None
                for obj in objs:
                    if not 0.48 <= obj.score <= 1:
                        continue
                    row = self._hand(obj, now, count == 1, ambient)
                    if row is _PARTIAL_HAND:
                        partial = row
                    elif row is not None:
                        return row
                return partial
            objs = self._detector.detect(
                img, conf_th=0.7, iou_th=0.45, conf_th2=0.8, landmarks_rel=False
            )
            obj = max(objs, key=lambda o: o.score, default=None)
            if obj is None or obj.score < 0.7:
                return None
            return self._hand(obj, now, len(objs) == 1)
        # Explicit max-area selection works with both sorted and unsorted SDK results.
        opts = {"keypoint_th": 0.5} if self.mode == "pose" else {}
        objs = self._detector.detect(img, conf_th=0.5, iou_th=0.45, **opts)
        obj = max(objs, key=lambda o: o.w * o.h if o.score >= 0.5 else 0, default=None)
        if obj is None or obj.score < 0.5:
            return None
        box = _rect(obj)
        if not box:
            return None
        if self.mode == "pose":
            raw = obj.points
            if len(raw) < 34:
                return None
            p = [_xy(raw, i) for i in range(0, 34, 2)]
            if not all(p[i] for i in (5, 6, 9, 10)):
                return None
            return _pose_shape(p), box, [pt for pt in p if pt]
        if self._last_box:
            x, y, w, h = self._last_box
            if (
                _dist((x + w / 2, y + h / 2), (box[0] + box[2] / 2, box[1] + box[3] / 2))
                > max(45, 0.60 * w)
                or not 0.58 * w < box[2] < 1.7 * w
            ):
                self._reset()
        return self._face(img, obj, box, now)

    def step(self, img):
        return self._step(img, self._clock(), False)

    def ambient(self, img, now):
        """One detection signal, without scorekeeping, hints or overlay data."""
        if not self._responsive and self.mode != "smile":
            raise ValueError("Unsupported companion mode")
        return self._step(img, now, True)

    def _step(self, img, now, ambient):
        if self._detector is None:
            raise RuntimeError("互动引擎已关闭")
        if img.width() != _W or img.height() != _H or img.format() != self._format.FMT_RGB888:
            raise ValueError("互动需要 640×480 RGB888 画面")
        if self._prev_time is not None and (now < self._prev_time or now - self._prev_time > 0.85):
            self._reset()
        self._prev_time = now
        result = self._observe(img, now, ambient)
        pose = self.mode == "pose"
        if not result or result is _PARTIAL_HAND:
            self._candidate = self._eye_closed = None
            # Bridge a brief detector dropout, never emit a gesture on it.
            if not self._responsive or now - self._seen > 0.22:
                self._wave = None
            self._eye_open = False
            if (self._seen != -math.inf or self._last_box is not None) and now - self._seen >= 0.42:
                self._reset()
            if ambient:
                return "partial" if result is _PARTIAL_HAND else ""
            out = dict(
                title=MODES[self.mode],
                detail=_FIND[self.mode],
                action="idle",
                event="idle",
                score=0,
            )
            if result is _PARTIAL_HAND:
                out.update(partial=True, detail="把整只手移到画面中间")
            return out
        shape, box, points = result
        self._last_box = box
        if not self._responsive and shape in ("blink", "wave"):
            self._held, self._hold_until = shape, now + 0.46
        if now < self._hold_until:
            shape = self._held
        if shape != self._candidate:
            self._candidate, self._since = shape, now
        stable_for = 0.08 if self._responsive else 0.12
        ready = shape and (shape in ("blink", "wave") or now - self._since >= stable_for)
        if shape:
            self._seen = now
        elif now - self._seen >= 0.42:
            self._latched = None
        if ambient:
            if ready:
                return shape
            return "hand" if self._responsive else "face"
        score = 0
        if (
            ready
            and self._latched != shape
            and now - self._last_reward >= 1.15
            and (not pose or shape == _CHALLENGE[self._target][0])
        ):
            self._latched, self._last_reward = shape, now
            score = 1
            if pose:
                self._target = (self._target + 1) % len(_CHALLENGE)
        title, action = _EVENTS[shape] if ready else (MODES[self.mode], "idle")
        if pose:
            hint = "第%d招 " % (self._target + 1) + _CHALLENGE[self._target][1]
        else:
            hints = _HINTS[self.mode]
            hint = hints[int(now / 4) % len(hints)]
        out = dict(
            title=title,
            detail=hint,
            action=action,
            score=score,
            event=shape if ready else "idle",
            bbox=box,
            points=points,
        )
        if self._responsive:
            out["waving"] = self.waving(now)
        return out

    def waving(self, now):
        return bool(self._wave and now - self._wave.motion < 0.26)
