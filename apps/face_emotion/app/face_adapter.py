"""Per-frame MaixCAM2 face detection and grayscale expression classifier."""

from pathlib import Path
from pinea_hal import models
from pinea_vision import VisionAdapter


class FaceAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._align = None
        self._classifier = None
        self._thumbnail = VisionAdapter()

    def request(self, key, value):
        if key == "freeze":
            return super().request(key, value)
        if key != "model":
            return None
        self.close()
        self.error = None
        try:
            if value != "face_emotion":
                raise ValueError
            self._acquire()
            from maix import camera, image, nn

            self._image = self._thumbnail._image = image
            original = models.model_path("yolov8n_face")
            if Path(original).is_file():
                detector = nn.YOLOv8(model=original, dual_buff=False)
            else:
                detector = nn.YOLO11(model=models.model_path("yolo11s_face"), dual_buff=False)
            self._detector = detector
            self._align = nn.FaceLandmarks(model="")
            self._classifier = nn.Classifier(
                model=models.model_path("face_emotion"), dual_buff=False
            )
            labels = self._classifier.labels
            if len(labels) != 7:
                raise ValueError
            self._labels = tuple(
                "".join(ch for ch in str(label)[:32] if ch.isprintable() and ch not in "|,")
                for label in labels
            )
            self._camera = camera.Camera(
                detector.input_width(), detector.input_height(), detector.input_format()
            )
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def _objects(self, img):
        self._thumbnail._frame = None
        objects = self._detector.detect(img, conf_th=0.5, iou_th=0.45, sort=1)
        model = self._classifier
        w, h = model.input_width(), model.input_height()
        for obj in objects:
            crop = self._align.crop_image(img, obj.x, obj.y, obj.w, obj.h, obj.points, w, h, 0.9)
            if not crop:
                continue
            gray = crop.to_format(self._image.Format.FMT_GRAYSCALE)
            scores = model.classify(gray, softmax=True)
            if len(scores) != 7:
                continue
            by_class = [None] * 7
            for idx, score in scores:
                if 0 <= idx < 7 and 0 <= score <= 1:
                    by_class[idx] = f"{self._labels[idx]},{round(score * 1000)}"
            if None in by_class:
                continue
            if self._thumbnail._frame is None:
                self._thumbnail._frame = crop
            yield f"{obj.x} {obj.y} {obj.w} {obj.h}|" + "|".join(by_class)

    def media(self, path, w, h, zoom=False):
        if path == "@first":
            return self._thumbnail.media("@camera", w, h, zoom)
        return super().media(path, w, h, zoom)

    def close(self):
        self._thumbnail.close()
        self._align = None
        self._classifier = None
        super().close()
