"""Local preview on MaixCAM2. No physical output without a separate foreground action."""

from pinea_vision import VisionAdapter
from pinea_hal import sensors, models
from pathlib import Path
from itertools import islice
import time

ID = "face_recognizer"


class SensorAdapter(sensors.GuardedPreview, VisionAdapter):
    sensor_id = ID

    def _setup(self, nn):
        self.folder = Path("/root/.pineadesk/face_recognizer")
        self.database = self.folder / "known.bin"
        self._detector = nn.FaceRecognizer(
            detect_model=models.model_path("yolo11s_face"),
            feature_model=models.model_path("insghtface_webface_r50"),
            dual_buff=False,
        )
        if self.database.exists():
            self._protected()
            result = self._detector.load_faces(str(self.database))
            if result is not None and int(result) != 0:
                raise OSError
        self.last_single = False

    def _protected(self):
        import os, stat

        for obj in (self.folder, self.database):
            if obj.resolve() != obj:
                raise OSError
            if obj.exists():
                s = obj.lstat()
                if s.st_uid != os.getuid() or s.st_mode & 0o077:
                    raise OSError
                if obj == self.database and (
                    not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size > 2097152
                ):
                    raise OSError

    def _control(self, value):
        if value == "clear":
            self._protected()
            if self.database.exists():
                self.database.unlink()
            for _ in range(len(self._detector.labels) - 1):
                self._detector.remove_face(0)
            return "cleared"
        if value != "learn":
            return "blocked"
        # Extract a feature only from a new single-subject frame, never reuse
        # a stale dual-buffer result or the last face seen before confirmation.
        if not self.last_single:
            return "single"
        n = len(self._detector.labels) - 1
        if n >= 32:
            return "limit"
        self._frame = None
        pic = self._camera.read(block_ms=500)
        if pic is None:
            return "single"
        faces = self._detector.recognize(pic, 0.5, 0.45, 0.85, True, True)
        if len(faces) != 1:
            return "single"
        if int(faces[0].class_id) != 0:
            return "known"
        import os, tempfile

        self._protected()
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._protected()
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            target = Path(folder) / "enrolled.bin"
            self._detector.add_face(faces[0], f"id_{n + 1}")
            try:
                if len(self._detector.labels) != n + 2:
                    raise OSError
                status = self._detector.save_faces(str(target))
                if status is not None and int(status) != 0:
                    raise OSError
                if not target.is_file() or not 0 < target.stat().st_size <= 2097152:
                    raise OSError
                target.chmod(0o600)
                with target.open("r+b") as f:
                    os.fsync(f.fileno())
                os.replace(target, self.database)
            except Exception:
                if len(self._detector.labels) == n + 2:
                    self._detector.remove_face(n)
                raise
        return "saved"

    def _process(self, pic):
        faces = list(islice(self._detector.recognize(pic, 0.5, 0.45, 0.85, False, False), 32))
        self.last_single = len(faces) == 1
        known = sum(int(o.class_id) > 0 for o in faces)
        return (
            faces,
            (f"已识别 {known} 人" if faces else "等待人脸"),
            f"已登记 {len(self._detector.labels) - 1} 人",
        )
