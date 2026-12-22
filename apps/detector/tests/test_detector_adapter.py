"""Synthetic SDK and managed display timestamps. No sensor access."""

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK/app"))
spec = importlib.util.spec_from_file_location("detector_driver", ROOT / "app/object_adapter.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock(labels=("person", "apple"))
        self.model.input_width.return_value = self.model.input_height.return_value = 320
        self.model.input_format.return_value = 1
        self.model.detect.return_value = [NS(class_id=1, score=0.951, x=13, y=25, w=90, h=100)]
        self.cam = Mock()
        self.img = self.cam.read.return_value
        self.img.width.return_value = 320
        self.img.height.return_value = 320
        self.maix = NS(
            nn=NS(YOLOv5=Mock(return_value=self.model)),
            camera=NS(Camera=Mock(return_value=self.cam)),
            image=NS(Fit=NS(FIT_COVER=7)),
        )
        modules = patch.dict(sys.modules, {"maix": self.maix})
        modules.start()
        self.addCleanup(modules.stop)
        self.a = driver.ObjectAdapter()
        self.addCleanup(self.a.close)

    def open(self):
        self.assertEqual(self.a.request("model", "yolov5s"), ("vision", "ready"))
        self.maix.nn.YOLOv5.assert_called_once_with(
            model="/root/models/yolov5s.mud", dual_buff=False
        )
        self.maix.camera.Camera.assert_called_once_with(320, 320, 1)

    def test_actual_calls_and_top_result(self):
        self.open()
        kind, packet = self.a.read()
        self.assertEqual(kind, "frame")
        self.assertEqual(packet.splitlines()[1:], ["13 25 90 100 951|apple"])
        self.model.detect.assert_called_once_with(self.img, conf_th=0.5, iou_th=0.45)

    def test_segment_times_from_first_submission(self):
        self.open()
        with patch.object(
            driver.time, "monotonic_ns", side_effect=[1000, 3000, 8000, 15000, 21000, 30000, 50000]
        ):
            first = self.a.read()
            self.a.presented()
            self.a.presented()
            second = self.a.read()
        self.assertEqual(first[1].splitlines()[0].split()[2:], ["0"] * 6)
        self.assertEqual(second[1].splitlines()[0].split()[2:], "2 5 7 14 20 1".split())

    def test_fallback_timings_and_pause(self):
        self.open()
        self.a.read()
        self.assertEqual(self.a.read()[1].splitlines()[0].split()[-1], "0")
        self.a.request("freeze", "1")
        self.assertIsNone(self.a.read())
        self.assertEqual(self.cam.read.call_count, 2)
        self.a.request("freeze", "0")
        self.assertEqual(self.a.read()[1].splitlines()[0].split()[2:], ["0"] * 6)
        self.a.close()
        self.a.close()
        self.cam.close.assert_called_once()

    def test_invalid_model_and_camera_error(self):
        self.assertEqual(self.a.request("model", "foo"), ("vision", "error"))
        self.open()
        self.cam.read.side_effect = RuntimeError("offline")
        self.assertEqual(self.a.read(), ("vision", "error"))
        self.cam.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
