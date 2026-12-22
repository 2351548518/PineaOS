"""One in-memory reference patch, discarded on exit."""

from pinea_hal import models
from pinea_vision import VisionAdapter


class LearningAdapter(VisionAdapter):
    active = False

    def request(self, key, value):
        if key == "freeze":
            return super().request(key, value)
        if key == "reset":
            self.active = False
            return
        try:
            if key == "select" and self._frame is not None:
                x, y, w, h = map(int, value.split())
                if x < 0 or y < 0 or x + w > 640 or y + h > 480 or w < 20 or h < 20:
                    return None
                self._detector.init(self._frame, x, y, w, h)
                self.active = True
                self._paused = False
            elif key == "model" and value == "mixformer":
                self.close()
                self.active = False
                self.error = None
                self._acquire()
                from maix import image, camera, nn

                self._image = image
                self._detector = nn.MixFormerV2(models.model_path("mixformer_v2"), 200, 60)
                self._camera = camera.Camera(640, 480, self._detector.input_format())
                return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def read(self):
        if self._camera is None or self._paused:
            return
        try:
            self._frame = None
            img = self._camera.read()
            if img is None:
                return
            self._frame = img
            if not self.active:
                return "frame", ""
            r = self._detector.track(img, 0.5)
            return "frame", "%d %d %d %d %d" % (r.x, r.y, r.w, r.h, round(1000 * r.score))
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"
