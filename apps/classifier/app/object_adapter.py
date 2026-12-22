"""Local mobilenetv2 inference with completed-frame timings. No file or network I/O."""

import time
from pinea_hal import models
from pinea_vision import VisionAdapter


class ObjectAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._timing = None
        self._present = None

    def request(self, key, value):
        if key == "freeze":
            self._timing = self._present = None
            return super().request(key, value)
        if key != "model":
            return None
        self.close()
        self.error = None
        try:
            if value != "mobilenetv2":
                raise ValueError("unexpected model")
            self._acquire()
            from maix import nn, image, camera

            self._method = "mobilenetv2"
            self._image = image
            self._detector = model = nn.Classifier(
                model=models.model_path("mobilenetv2"), dual_buff=False
            )
            self._labels = tuple(model.labels)
            self._camera = camera.Camera(640, 480, model.input_format())
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def _name(self, index):
        raw = self._labels[index] if 0 <= index < len(self._labels) else str(index)
        return "".join(ch for ch in str(raw)[:96] if ch.isprintable() and ch != "|")

    def presented(self):
        # Called immediately after the managed host submits this frame. Ignore
        # UI-only re-paints and never use a paused interval for the next frame.
        if self._timing is not None and self._present is None and not self._paused:
            self._present = time.monotonic_ns()

    def _previous(self, now):
        if self._timing is None:
            return "0 0 0 0 0 0"
        start, acquired, inferred = self._timing
        until = self._present or now
        intervals = (
            acquired - start,
            inferred - acquired,
            until - inferred,
            until - start,
            now - start,
        )
        return " ".join(str(max(0, t // 1000)) for t in intervals) + (
            " 1" if self._present else " 0"
        )

    def read(self):
        if self._paused or self._camera is None:
            return None
        try:
            self._frame = None
            start = time.monotonic_ns()
            img = self._camera.read()
            if img is None:
                self._timing = self._present = None
                return None
            model = self._detector
            crop = img.resize(model.input_width(), model.input_height(), self._image.Fit.FIT_COVER)
            acquired = time.monotonic_ns()
            results = model.classify(crop)
            inferred = time.monotonic_ns()
            rows = []
            if len(results):
                index, confidence = results[0]
                rows.append(f"{round(1000 * confidence)}|{self._name(int(index))}")
            rows.insert(0, f"{img.width()} {img.height()} {self._previous(start)}")
            self._timing = start, acquired, inferred
            self._present = None
            self._frame = img
            return "frame", "\n".join(rows)
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def close(self):
        self._timing = self._present = None
        super().close()
