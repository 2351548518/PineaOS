"""MaixCAM2 local inference. Preview and geometry are valid for one frame."""

from itertools import islice
from pinea_hal import models
from pinea_vision import VisionAdapter


class FaceAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._mesh = None

    def request(self, key, value):
        if key == "freeze":
            return super().request(key, value)
        if key != "model":
            return None
        self.close()
        self.error = None
        try:
            if value != "face_landmarks":
                raise ValueError
            self._acquire()
            from maix import camera, image, nn

            self._image = image
            detector = nn.YOLO11(model=models.model_path("yolo11s_face"), dual_buff=False)
            self._detector = detector
            self._mesh = nn.FaceLandmarks(model=models.model_path("face_landmarks"))
            self._camera = camera.Camera(
                detector.input_width(), detector.input_height(), detector.input_format()
            )
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def _objects(self, img):
        objects = self._detector.detect(img, conf_th=0.5, iou_th=0.45, sort=1)
        for obj in islice(objects, 4):
            crop = self._mesh.crop_image(img, obj.x, obj.y, obj.w, obj.h, obj.points)
            if not crop:
                continue
            result = self._mesh.detect(crop, 0.5, True, False)
            if not result or not result.valid:
                continue
            xy, z = result.points, result.points_z
            if len(xy) != 956 or len(z) != 478:
                continue
            # Absolute coordinates let Rust switch density even on a frozen frame.
            yield " ".join(map(str, xy)) + "|" + " ".join(map(str, z))

    def close(self):
        self._mesh = None
        super().close()
