"""On-board synthetic NPU check. No camera, display, network or file outputs.

python3 tests/pet_face_probe.py [face|smile] [yolov8n_face|yolo11s_face]
"""

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pet_vision


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def synthetic(image):
    # Draw an asymmetric, non-photographic test chart, with initialized RGB storage.
    img = image.from_bytes(
        640, 480, image.Format.FMT_RGB888, b"\x20\x36\x4a" * (640 * 480), copy=True
    )
    ink = image.Color.from_rgb(45, 30, 21)
    img.draw_circle(320, 240, 119, image.Color.from_rgb(244, 190, 120), -1)
    for x in (272, 368):
        img.draw_circle(x, 209, 16, image.Color.from_rgb(250, 249, 240), -1)
        img.draw_circle(x + 1, 209, 9, ink, -1)
    img.draw_line(320, 224, 312, 252, ink, 5)
    img.draw_line(312, 252, 328, 252, ink, 5)
    for a, b in ((280, 287), (360, 287)):
        img.draw_line(a, b, 320, 304, ink, 6)
    return img


class Box:
    def detect(self, img, **opts):
        return [
            SimpleNamespace(
                x=200,
                y=120,
                w=240,
                h=240,
                score=0.99,
                points=[272, 209, 368, 209, 320, 252, 280, 287, 360, 287],
            )
        ]


class Trace:
    """Forward actual calls and inspect metadata without writing pixels or labels."""

    def __init__(self, module, image, info):
        self.module, self.fmt, self.info = module, image.Format, info

    def __getattr__(self, name):
        return getattr(self.module, name)

    def crop_image(self, *args):
        crop = self.module.crop_image(*args)
        check(crop is not None and crop.width() > 0 and crop.height() > 0, "no aligned crop")
        self.info["crop"] = [crop.width(), crop.height()]
        return crop

    def detect(self, crop, *args):
        check(crop.format() == self.fmt.FMT_RGB888, "wrong landmark input format")
        res = self.module.detect(crop, *args)
        check(res is not None, "no landmark result object")
        self.info["landmark_call"] = True
        self.info["synthetic_valid"] = bool(res.valid)
        if res.valid:
            check(len(res.points) >= 2 * 388, "incomplete landmark result")
            self.info["point_pairs"] = len(res.points) // 2
        return res

    def classify(self, gray, **opts):
        check(gray.format() == self.fmt.FMT_GRAYSCALE, "wrong classifier input format")
        check(
            (gray.width(), gray.height()) == (self.input_width(), self.input_height()),
            "wrong crop size",
        )
        top = self.module.classify(gray, **opts)
        check(
            top and len(top[0]) == 2 and 0 <= top[0][0] < len(self.labels), "bad classifier index"
        )
        check(math.isfinite(top[0][1]) and 0 <= top[0][1] <= 1.001, "bad classifier confidence")
        self.info["grayscale_call"] = True
        self.info["classes"] = len(self.labels)
        return top


def probe(mode, model=None):
    from maix import image

    img = synthetic(image)
    engine = pet_vision.Engine(mode, model)
    # Retain the actual first stage to test the same memory footprint as a session.
    original = engine._detector
    try:
        info = dict(mode=mode, model=engine.model, synthetic_box=True)
        engine._detector = Box()
        engine._landmarks = Trace(engine._landmarks, image, info)
        if mode == "smile":
            engine._classifier = Trace(engine._classifier, image, info)
        result = engine.step(img)
        check(result["score"] == 0, "unconfirmed synthetic reward")
        check(
            info.get("landmark_call" if mode == "face" else "grayscale_call"),
            "second stage not reached",
        )
        return info
    finally:
        engine._detector = original
        engine.close()


if __name__ == "__main__":
    if len(sys.argv) > 3 or (len(sys.argv) > 1 and sys.argv[1] not in ("face", "smile")):
        raise SystemExit("usage: pet_face_probe.py [face|smile] [yolov8n_face|yolo11s_face]")
    for mode in sys.argv[1:2] or ("face", "smile"):
        print(
            "PASS", json.dumps(probe(mode, sys.argv[2] if len(sys.argv) == 3 else None)), flush=True
        )
