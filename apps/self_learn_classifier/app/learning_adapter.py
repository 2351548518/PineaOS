"""SelfLearnClassifier bridge. No file writes on startup or per-frame updates."""

import math
import os
from pathlib import Path
import shutil
import tempfile

from pinea_hal import models
from pinea_vision import VisionAdapter

_STORE = Path("/root/.pineadesk/self_learn_classifier")
_LEGACY = Path("/root/my_classes.bin")
_MODEL = models.model_path("mobilenet_v2_no_top")
# A persisted empty state prevents reimporting the read-only original on restart.
_EMPTY = b"PINEA_EMPTY_CLASSIFIER_1\n"


def _empty(path):
    return path.stat().st_size == len(_EMPTY) and path.read_bytes() == _EMPTY


def _publish(temp, target):
    """Publish only complete, nonempty artifacts on the same filesystem."""
    if not temp.is_file() or temp.stat().st_size < 1:
        raise IOError("missing classifier output")
    os.chmod(temp, 0o600)
    with temp.open("rb+") as f:
        os.fsync(f.fileno())
    os.replace(temp, target)
    if os.name == "posix":
        directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


class LearningAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._pending = None
        self._origin = "blank"
        self._undo = False
        self._trained = 0
        self._manual_pause = False

    def _source(self):
        private = _STORE / "classes.bin"
        if private.exists():
            return private
        if _LEGACY.is_file():
            return _LEGACY
        return None

    def _load(self, source):
        """Release the old model first. Keep at most one SDK network resident."""
        from maix import nn

        self._detector = None
        self._detector = model = nn.SelfLearnClassifier(model=_MODEL)
        self._labels = []
        self._undo = False
        self._origin = "blank"
        if source is None:
            return
        if _empty(source):
            self._undo = (_STORE / "undo.bin").is_file()
            return
        labels = list(model.load(str(source)) or [])
        count = model.class_num()
        self._labels = [
            str(labels[i]) if i < len(labels) else f"Class {i + 1}" for i in range(count)
        ]
        self._origin = "legacy" if source == _LEGACY else "private"

    def _crop(self, img):
        return img.resize(
            self._detector.input_width(), self._detector.input_height(), self._image.Fit.FIT_COVER
        )

    def _objects(self, img):
        model = self._detector
        count = model.class_num()
        score, label = "-", ""
        if count:
            result = model.classify(self._crop(img))
            if len(result):
                kind, similarity = int(result[0][0]), float(result[0][1])
                if 0 <= kind < len(self._labels) and math.isfinite(similarity):
                    score = f"{similarity:.3f}"
                    label = "".join(c for c in self._labels[kind][:64] if c.isprintable())
        yield f"{count} {model.sample_num()} {self._trained} {self._origin} {int(self._undo)} {score}"
        if label:
            yield label

    def _commit(self, operation):
        # Working artifacts are unique to this confirmed operation. A failed
        # save, cancelled preview or partial write cannot replace classes.bin.
        _STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
        current = _STORE / "classes.bin"
        undo = _STORE / "undo.bin"
        with tempfile.TemporaryDirectory(prefix=".train-", dir=_STORE) as tmp:
            stage = Path(tmp) / "model.bin"
            if operation == "clear":
                source = self._source()
                if source is None or _empty(source):
                    raise ValueError("no data")
                saved = Path(tmp) / "backup.bin"
                shutil.copyfile(source, saved)
                _publish(saved, undo)
                stage.write_bytes(_EMPTY)
                _publish(stage, current)
                self._detector.clear()
                self._labels = []
                self._origin, self._undo, self._trained = "blank", True, 0
                return "cleared"
            if operation == "undo":
                if not self._undo or not _empty(current) or not undo.is_file():
                    raise ValueError("no snapshot")
                shutil.copyfile(undo, stage)
                self._load(stage)
                if not self._detector.class_num():
                    raise ValueError("invalid snapshot")
                _publish(stage, current)
                self._trained = 0
                return "restored"

            model = self._detector
            before_classes, before_samples = model.class_num(), model.sample_num()
            if operation == "class":
                model.add_class(self._crop(self._frame))
                if model.class_num() != before_classes + 1:
                    raise RuntimeError("class not added")
                self._labels.append(f"Class {before_classes + 1}")
            elif operation == "sample":
                model.add_sample(self._crop(self._frame))
                if model.sample_num() <= before_samples:
                    raise RuntimeError("sample not added")
            elif operation == "train":
                if model.learn() <= 0:
                    return "unchanged"
            else:
                raise ValueError("unexpected action")
            result = model.save(str(stage), labels=self._labels)
            # Some SDK builds report write failure via err.Err rather than
            # raising an exception. A partial file must not become active.
            if result is False:
                raise IOError("classifier save rejected")
            if result is not None and result is not True and result != 0:
                from maix import err

                if result != err.Err.ERR_NONE:
                    raise IOError("classifier save failed")
            _publish(stage, current)
            self._origin, self._undo = "private", False
            if operation == "train":
                self._trained += 1
            return operation

    def request(self, key, value):
        if key == "model":
            self.close()
            self.error = None
            try:
                if value != "mobilenet_v2_no_top":
                    raise ValueError("unsupported model")
                self._acquire()
                from maix import camera, image

                self._method = "learning"
                self._image = image
                self._load(self._source())
                self._camera = camera.Camera(640, 480)
                return "vision", "ready"
            except Exception as exc:
                self._diagnose(exc)
                self.close()
                return "vision", "error"
        if key == "freeze" and self._pending is None:
            self._manual_pause = value == "1"
            return super().request(key, value)
        if key == "learn_cancel":
            self._pending = None
            self._paused = self._manual_pause
            return "learning", "cancelled"
        if key == "learn_prepare":
            if (
                self._pending
                or self._frame is None
                or value not in ("class", "sample", "train", "clear", "undo")
            ):
                return "learning", "denied"
            if value in ("sample", "train", "clear") and not self._detector.class_num():
                return "learning", "empty"
            if value == "undo" and not self._undo:
                return "learning", "denied"
            self._pending = value
            self._paused = True
            return "learning", "prepared"
        if key == "learn_commit":
            if self._pending is None or value != self._pending or not self._paused:
                return "learning", "denied"
            self._pending = None
            self._manual_pause = self._paused = False
            try:
                return "learning", self._commit(value)
            except Exception as exc:
                self._diagnose(exc)
            # Let the failed operation's traceback release any SDK references
            # before restoring the last successfully published model.
            try:
                self._load(self._source())
                return "learning", "failed"
            except Exception as exc:
                self._diagnose(exc)
                self.close()
                return "vision", "error"
        return None

    def close(self):
        self._pending = None
        self._manual_pause = self._undo = False
        self._trained = 0
        super().close()
