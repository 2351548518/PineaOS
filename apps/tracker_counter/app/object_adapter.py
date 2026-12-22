"""MaixCAM2 YOLO11 + ByteTrack. The Rust page owns counting and overlays."""

from itertools import islice
from pinea_hal import models
from pinea_vision import VisionAdapter


class ObjectAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._tracks = self._object = None

    def request(self, key, value):
        if key == "freeze":
            return super().request(key, value)
        if key != "model":
            return None
        self.close()
        self.error = None
        try:
            if value != "tracker yolo11s":
                raise ValueError("unknown tracker")
            self._acquire()
            from maix import camera, nn, tracker, image

            self._image = image
            self._method = "tracker"
            self._detector = model = nn.YOLO11(model=models.model_path("yolo11s"), dual_buff=True)
            self._camera = camera.Camera(
                model.input_width(), model.input_height(), model.input_format()
            )
            self._tracks = tracker.ByteTracker(120, 0.4, 0.6, 0.8, 10)
            self._object = tracker.Object
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            self.close()
            return "vision", "error"

    def _objects(self, img):
        detections = self._detector.detect(img, conf_th=0.3, iou_th=0.45)
        people = [
            self._object(o.x, o.y, o.w, o.h, o.class_id, o.score)
            for o in detections
            if o.class_id == 0
        ]
        # Empty updates are necessary to age lost tracks.
        tracks = self._tracks.update(people)
        yield str(len(tracks))
        for track in islice((t for t in tracks if not t.lost), 128):
            history = track.history
            if not history:
                continue
            last = history[-1]
            fields = [track.id, round(track.score * 1000), last.x, last.y, last.w, last.h]
            for item in history[:-1]:
                fields.extend((item.x + item.w // 2, item.y + item.h // 2))
            yield " ".join(str(int(x)) for x in fields)

    def close(self):
        self._tracks = self._object = None
        super().close()
