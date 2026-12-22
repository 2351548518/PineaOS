"""Synthetic SDK tests. These never import actual Maix, create files or use camera hardware."""

import contextlib
import io
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from pinea_vision import VisionAdapter

MODELS = {
    "hands": "hand_landmarks",
    "classify": "yolo11n_pose",
    "pose": "yolo11s_pose",
    "obb": "yolo11n_obb",
    "mask": "yolo11n_seg",
    "depth": "depth_anything_v2_vits",
    "ocr": "pp_ocr",
}


class Picture:
    def __init__(self, w=640, h=480, fmt=2):
        self.w = w
        self.h = h
        self.fmt = fmt

    def width(self):
        return self.w

    def height(self):
        return self.h

    def format(self):
        return self.fmt

    def to_format(self, fmt):
        return Picture(self.w, self.h, fmt)

    def resize(self, w, h, fit):
        return Picture(w, h, self.fmt)

    def to_bytes(self):
        return bytes(self.w * self.h * (3 if self.fmt == 1 else 1))


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.img = Picture()
        self.cam = Mock()
        self.cam.read.return_value = self.img
        self.camera = NS(Camera=Mock(return_value=self.cam))
        self.nn = Mock()
        self.det = Mock()
        self.det.input_width.return_value = 320
        self.det.input_height.return_value = 256
        self.det.input_format.return_value = 2
        self.det.labels = ["demo", "left"]
        self.det.detect.return_value = []
        for name in ("YOLO11", "DepthAnything", "HandLandmarks", "PP_OCR"):
            getattr(self.nn, name).return_value = self.det
        image = NS(
            Format=NS(FMT_RGB888=1),
            Fit=NS(FIT_FILL=2, FIT_CONTAIN=3, FIT_COVER=4),
            CMap=NS(TURBO=5),
            COLOR_RED=6,
        )
        fake = NS(camera=self.camera, image=image, nn=self.nn)
        block = patch.dict(sys.modules, {"maix": fake})
        block.start()
        self.addCleanup(block.stop)
        self.obj = NS(
            x=1,
            y=2,
            w=10,
            h=11,
            class_id=1,
            score=0.7842,
            angle=math.pi / 2,
            points=list(range(34)),
            seg_mask=object(),
            get_obb_points=lambda: [1, 2, 11, 2, 11, 13, 1, 13],
        )
        self.ad = VisionAdapter()
        self.addCleanup(self.ad.close)

    def open(self, mode):
        params = "0.7 0.45 0.8" if mode == "hands" else "0.5 0.45 0.5"
        self.assertEqual(
            self.ad.request("model", f"{mode} {MODELS[mode]} {params}"), ("vision", "ready")
        )
        self.assertIsNone(self.ad.error)

    def row(self):
        name, body = self.ad.read()
        self.assertEqual(name, "frame")
        header, content = body.split("\n", 1)
        self.assertRegex(header, r"^640 480 \d+$")
        return content.split("|")

    def test_hands_coordinates_and_angles(self):
        self.open("hands")
        self.camera.Camera.assert_called_once_with(640, 480, 2)
        self.obj.points = list(range(71))
        self.det.detect.return_value = [self.obj]
        header, pts, label = self.row()
        self.det.detect.assert_called_once_with(
            self.img, conf_th=0.7, iou_th=0.45, conf_th2=0.8, landmarks_rel=False
        )
        self.det.draw_hand.assert_called_once_with(self.img, 1, self.obj.points, 3, 6, box=True)
        self.assertEqual(header, "1 2 10 11 784 1 90")
        self.assertEqual(len(pts.split()), 71)
        self.assertEqual(label, "left")

    def test_body_keypoints_and_classifier(self):
        self.det.detect.return_value = [self.obj]
        for method in ("pose", "classify"):
            self.open(method)
            header, points, label = self.row()
            self.assertEqual(len(points.split()), 34)
            self.det.detect.assert_called_with(self.img, conf_th=0.5, iou_th=0.45, keypoint_th=0.5)
            self.det.draw_pose.assert_called_with(self.img, self.obj.points, 8, 6)
            self.assertEqual(label, "left")
        self.nn.YOLO11.assert_called_with(model="/root/models/yolo11n_pose.mud", dual_buff=False)
        self.camera.Camera.assert_called_with(320, 256, 2, fps=60)
        self.cam.close.assert_called_once()

    def test_segmentation_and_oriented_boxes(self):
        self.det.detect.return_value = [self.obj]
        self.open("mask")
        self.assertEqual(self.row(), ["1 2 10 11 784 1 0", "", "left"])
        self.det.draw_seg_mask.assert_called_once_with(
            self.img, 1, 2, self.obj.seg_mask, threshold=127
        )
        self.open("obb")
        self.obj.angle = 0.5  # YOLO11 outputs a half-turn fraction, not radians.
        header, points, label = self.row()
        self.assertEqual(header, "1 2 10 11 784 1 90")
        self.assertEqual(points, "1 2 11 2 11 13 1 13")
        self.assertIn("90°", label)

    def test_ocr_single_line_unicode_and_object_cap(self):
        self.open("ocr")
        self.nn.PP_OCR.assert_called_once_with("/root/models/pp_ocr.mud")
        sample = NS(box=NS(to_list=self.obj.get_obb_points), char_str=lambda: "示例|\nA\rB\x00")
        self.det.detect.return_value = [sample]
        self.assertEqual(self.row(), ["1 2 10 11 1000 0 0", "1 2 11 2 11 13 1 13", "示例AB"])
        self.det.detect.return_value = [sample] * 80
        self.assertEqual(len(self.ad.read()[1].splitlines()), 49)

    def test_depth_warmup_and_frame_conversion(self):
        self.open("depth")
        self.det.get_depth_image.side_effect = [None, Picture(128, 96)]
        self.assertIsNone(self.ad.read())
        self.assertIsNone(self.ad.media("@camera", 128, 96))
        self.assertRegex(self.ad.read()[1], r"^128 96 \d+$")
        self.det.get_depth_image.assert_called_with(self.img, 3, 5)
        self.assertEqual(self.ad.media("@camera", 32, 24), (32, 24, bytes(32 * 24 * 3)))
        self.assertIsNone(self.ad.media("/tmp/image", 32, 24))
        self.assertIsNone(self.ad.media("@camera", 65535, 1))

    def test_pause_keeps_last_frame_without_reading_camera(self):
        self.open("mask")
        self.assertEqual(self.ad.read()[0], "frame")
        self.ad.request("freeze", "1")
        self.assertIsNone(self.ad.read())
        self.cam.read.assert_called_once()
        self.assertEqual(len(self.ad.media("@camera", 64, 48, True)[2]), 64 * 48 * 3)
        self.ad.request("freeze", "0")
        self.assertEqual(self.ad.read()[0], "frame")
        self.ad.close()
        self.ad.close()
        self.cam.close.assert_called_once()
        self.assertIsNone(self.ad.media("@camera", 64, 48))
        self.assertIsNone(self.ad.read())

    def test_only_known_profiles_and_finite_thresholds(self):
        for bad in (
            "pose ../oops 0.5 0.5 0.5",
            "pose pp_ocr 0.5 0.5 0.5",
            "ocr pp_ocr nan 0.1 0.1",
            "mask yolo11n_seg 0.5 2 0.5",
            "depth depth_anything_v2_vits -1 0 0",
            "unknown",
        ):
            self.assertEqual(self.ad.request("model", bad), ("vision", "error"))
        self.camera.Camera.assert_not_called()

    def test_error_privacy_release_and_retry(self):
        self.open("ocr")
        self.det.detect.side_effect = RuntimeError("example text must be discarded")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(self.ad.read(), ("vision", "error"))
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.ad.error[0], "RuntimeError")
        self.assertIsInstance(self.ad.error[1], int)
        self.assertNotIn("example text", repr(vars(self.ad)))
        self.cam.close.assert_called_once()
        self.det.detect.side_effect = None
        self.open("ocr")
        self.assertEqual(self.ad.read()[0], "frame")


if __name__ == "__main__":
    unittest.main()
