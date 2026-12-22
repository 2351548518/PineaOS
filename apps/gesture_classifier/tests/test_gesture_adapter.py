"""Host-side tests. All Maix input is synthetic."""

from pathlib import Path
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT.parents[1] / "frameworks/PineaSDK/app")]
from gesture_adapter import GestureAdapter

SPEC = "hands hand_landmarks 0.7 0.45 0.8"


class GestureAdapterTests(unittest.TestCase):
    def setUp(self):
        self.obj = NS(
            x=30, y=40, w=100, h=150, score=0.949, class_id=1, angle=0.0, points=list(range(71))
        )
        self.model = Mock(labels=("left", "right"))
        self.model.detect.return_value = [self.obj]
        self.model.input_format.return_value = 7
        self.cam = Mock()
        self.frame = self.cam.read.return_value
        self.frame.width.return_value = 320
        self.frame.height.return_value = 224
        self.frame.format.return_value = 7
        self.frame.to_bytes.return_value = bytes(320 * 224 * 3)
        self.maix = NS(
            camera=NS(Camera=Mock(return_value=self.cam)),
            image=NS(Format=NS(FMT_RGB888=7)),
            nn=NS(HandLandmarks=Mock(return_value=self.model)),
        )
        modules = patch.dict(sys.modules, {"maix": self.maix})
        modules.start()
        self.addCleanup(modules.stop)
        self.adapter = GestureAdapter()
        self.addCleanup(self.adapter.close)

    def test_camera_shape_and_sdk_landmarks(self):
        self.assertIsNone(self.adapter.read())
        self.assertEqual(self.adapter.request("model", SPEC), ("vision", "ready"))
        self.maix.nn.HandLandmarks.assert_called_once_with(model="/root/models/hand_landmarks.mud")
        self.maix.camera.Camera.assert_called_once_with(320, 224, 7)
        key, frame = self.adapter.read()
        self.assertEqual(key, "frame")
        header, row = frame.splitlines()
        self.assertEqual(header.split()[:2], ["320", "224"])
        info, points, label = row.split("|")
        self.assertEqual(info, "30 40 100 150 949 1 0")
        self.assertEqual(label, "right")
        self.assertEqual(list(map(int, points.split())), self.obj.points)
        self.model.detect.assert_called_once_with(
            self.frame, conf_th=0.7, iou_th=0.45, conf_th2=0.8, landmarks_rel=False
        )
        self.model.draw_hand.assert_called_once()
        self.assertEqual(self.adapter.media("@camera", 320, 224)[2], bytes(320 * 224 * 3))

    def test_pausing_keeps_display_and_stops_capture(self):
        self.adapter.request("model", SPEC)
        self.adapter.read()
        self.adapter.request("freeze", "1")
        self.assertIsNone(self.adapter.read())
        self.assertEqual(self.cam.read.call_count, 1)
        self.assertIsNotNone(self.adapter.media("@camera", 320, 224))
        self.adapter.request("freeze", "0")
        self.adapter.read()
        self.assertEqual(self.cam.read.call_count, 2)
        self.adapter.close()
        self.adapter.close()
        self.cam.close.assert_called_once()
        self.assertIsNone(self.adapter.media("@camera", 320, 224))

    def test_rejects_other_models_and_malformed_options(self):
        for spec in ("classify yolo11n_pose 0.5 0.6 0.7", "hands ../other 1 1 1", SPEC + " 1"):
            self.assertEqual(self.adapter.request("model", spec), ("vision", "error"))
        self.maix.camera.Camera.assert_not_called()
        self.maix.nn.HandLandmarks.assert_not_called()

    def test_capture_error_releases_resources_and_allows_retry(self):
        self.adapter.request("model", SPEC)
        self.cam.read.side_effect = RuntimeError("camera busy")
        self.assertEqual(self.adapter.read(), ("vision", "error"))
        self.cam.close.assert_called_once()
        self.assertEqual(self.adapter.error[0], "RuntimeError")
        self.cam.read.side_effect = None
        self.assertEqual(self.adapter.request("model", SPEC), ("vision", "ready"))
        self.assertEqual(self.adapter.read()[0], "frame")

    @unittest.skipUnless(
        (ROOT / "src/gesture.weights").is_file(), "private gesture export not present"
    )
    def test_export_uses_distinct_four_class_parameters(self):
        data = (ROOT / "src/gesture.weights").read_bytes()
        self.assertEqual(len(data), 18 * 41 * 8)
        self.assertNotEqual(data[: 4 * 41 * 8], data[-4 * 41 * 8 :])


if __name__ == "__main__":
    unittest.main()
