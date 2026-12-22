"""Opt-in local peekaboo. Caller owns the frame, consent screen and IPC."""

from array import array
import math
import time

MODES = {"peek": ("躲猫猫", "单人居中一秒，藏好再回来")}
MODELS = {"peek": ("yolov8n_face",)}
_TARGET = (160, 80, 320, 320)


def _row(title, detail, action="idle", *, won=False, frame=False):
    row = dict(title=title, detail=detail, action=action, score=int(won))
    if frame:
        row["bbox"] = list(_TARGET)
    return row


def _centered(face):
    # FaceObject.score is the comparison score, not a detector confidence.
    x, y, w, h = face.x, face.y, face.w, face.h
    return (
        w >= 56
        and h >= 64
        and 0 <= x
        and x + w <= 640
        and 0 <= y
        and y + h <= 480
        and abs(x + w / 2 - 320) <= 92
        and abs(y + h / 2 - 240) <= 95
    )


def _wipe(buffer):
    if buffer is not None:
        for i in range(len(buffer)):
            buffer[i] = 0.0


def _unit(values):
    # Only the in-process reference outlives the call. No face crops or names.
    if not values or len(values) > 4096 or not all(math.isfinite(x) for x in values):
        return None
    norm = math.sqrt(sum(x * x for x in values))
    if not math.isfinite(norm) or norm < 1e-8:
        return None
    return array("f", (x / norm for x in values))


class Engine:
    """One anonymous reference, capped at three rounds. Never use for authentication."""

    def __init__(self, mode, model=None, *, clock=time.monotonic):
        if mode != "peek" or (model is not None and model not in MODELS["peek"]):
            raise ValueError("不支持的躲猫猫模型")
        from maix import nn

        self.mode = mode
        self.model = MODELS["peek"][0]
        self._clock = clock
        from pinea_models import model_path

        self._net = nn.FaceRecognizer(
            detect_model=model_path("yolov8n_face"),
            feature_model=model_path("insghtface_webface_r50"),
            dual_buff=False,
        )
        self._reference = None
        self.phase = "ready"
        self.rounds = 0
        self._reset()

    def _reset(self):
        self._since = self._last = None
        self._frames = 0

    def _held(self, now, seconds, frames):
        if self._last is None or not 0 <= now - self._last <= 0.85:
            self._since = now
            self._frames = 0
        self._last = now
        self._frames += 1
        return self._frames >= frames and now - self._since >= seconds

    def _release(self):
        _wipe(self._reference)
        self._reference = None
        self._net = None
        self._reset()

    def close(self):
        self._release()
        self.phase = "closed"

    def _detect(self, img, features=False):
        # The SDK computes internally, but exports vectors only on the gated
        # second pass. Never request a face crop or populate its face gallery.
        return self._net.recognize(img, 0.55, 0.45, 0.85, features, False)

    def _candidate(self, img):
        # Same frame, checked again. A changing detection count must fail closed.
        faces = self._detect(img, True)
        if len(faces) == 1 and _centered(faces[0]):
            return _unit(faces[0].feature)
        return None

    def step(self, img):
        if self.phase == "closed":
            raise RuntimeError("躲猫猫已结束")
        if self.phase == "done":
            return _row("三轮完成", "本轮记忆已清除", "done")
        try:
            return self._play(img)
        except BaseException:
            self.close()
            raise

    def _play(self, img):
        now = self._clock()
        faces = self._detect(img)
        if len(faces) > 1:
            self._reset()
            return _row("多人入镜，暂停啦", "请只留一人再继续", "nap")
        if self.phase == "hide":
            if faces:
                self._reset()
                return _row("轮到你藏啦", "完全离开画面，等我来找", "play")
            if self._held(now, 0.45, 3):
                self.phase = "seek"
                self._reset()
                return _row("你藏好啦", "现在回到方框里吧", "wake", frame=True)
            return _row("让我数一数", "再藏一小会儿", "nap")

        if not faces or not _centered(faces[0]):
            self._reset()
            if self.phase == "ready":
                return _row("准备躲猫猫", "单人正脸居中，保持一秒", frame=True)
            return _row("你在哪里呀", "再到方框里看着我", "play", frame=True)
        if self.phase == "ready":
            if not self._held(now, 1.0, 3):
                return _row("先别动呀", "请保持居中一秒", "busy", frame=True)
            self._reset()
            self._reference = self._candidate(img)
            if self._reference is None:
                return _row("请再靠近一点", "正对镜头，避开逆光", frame=True)
            self.phase = "hide"
            return _row("准备好啦", "离开画面，等我说藏好了", "play")

        candidate = self._candidate(img)
        try:
            # MaixCDK compares 0.5 + 0.5*cosine against 0.85 in its demo.
            # This game uses the equivalent raw cosine and never exposes it.
            match = (
                candidate is not None
                and len(candidate) == len(self._reference)
                and sum(x * y for x, y in zip(candidate, self._reference)) > 0.70
            )
        finally:
            _wipe(candidate)
        if not match:
            self._reset()
            return _row("我还在找呢", "回到原位，正对镜头", "busy", frame=True)
        if not self._held(now, 0.15, 2):
            return _row("让我看一看", "别动，马上就好", "busy", frame=True)
        self._reset()
        self.rounds += 1
        if self.rounds >= 3:
            self._release()
            self.phase = "done"
            return _row("三轮都找到啦", "本轮记忆已清除", "joy", won=True)
        self.phase = "hide"
        return _row("找到啦", f"躲猫猫 {self.rounds}/3 · 再藏一次", "joy", won=True)
