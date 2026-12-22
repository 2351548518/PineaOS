"""Maix SDK hand landmark input for the Rust gesture classifier.

Use the vendor gesture training aspect ratio, distinct from the general
hand-landmark viewer. The shared bridge owns frame lifetime, overlay drawing,
capture pause, error reporting and camera closure. No NumPy on this path.
"""

from pinea_hal import npu
from pinea_vision import VisionAdapter, _params


class GestureAdapter(VisionAdapter):
    def request(self, key, value):
        if key != "model":
            return super().request(key, value)
        self.close()
        self.error = None
        try:
            method, path, thresholds = _params(value)
            if method != "hands":
                raise ValueError("gesture model required")
            self._acquire()
            from maix import camera, image, nn

            model = npu.load_model(nn, method, path)
            self._detector = model
            self._method = method
            self._thresholds = thresholds
            self._image = image
            self._labels = tuple(model.labels)
            self._camera = camera.Camera(320, 224, model.input_format())
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"
