"""Mocked Maix calls only. No board access, assets, captures or network."""

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK" / "app"))
spec = importlib.util.spec_from_file_location(
    ROOT.name + "_driver", ROOT / "app" / "face_adapter.py"
)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class Tests(unittest.TestCase):
    def setUp(self):
        self.img = Mock()
        self.img.width.return_value = 640
        self.img.height.return_value = 480
        self.img.format.return_value = 4
        self.img.to_bytes.return_value = bytes(640 * 480 * 3)
        self.cam = Mock()
        self.cam.read.return_value = self.img
        self.nn = Mock()
        self.det = Mock()
        self.det.input_width.return_value = 640
        self.det.input_height.return_value = 480
        self.det.input_format.return_value = 4
        self.nn.YOLO11.return_value = self.det
        self.nn.YOLOv8.return_value = self.det
        self.mesh = self.nn.FaceLandmarks.return_value
        self.obj = NS(x=10, y=20, w=90, h=95, points=[21, 22] * 5)
        self.det.detect.return_value = [self.obj]
        self.camera = NS(Camera=Mock(return_value=self.cam))
        image = NS(Format=NS(FMT_RGB888=4, FMT_GRAYSCALE=1))
        self.driver = driver.FaceAdapter()
        sdk = NS(nn=self.nn, image=image, camera=self.camera)
        block = patch.dict(sys.modules, {"maix": sdk})
        block.start()
        self.addCleanup(block.stop)
        self.addCleanup(self.driver.close)
        self.classifier = self.nn.Classifier.return_value
        self.classifier.labels = ["angry", "disgust", "fear", "happy", "neutral", "sad", "surprise"]
        self.classifier.input_width.return_value = 48
        self.classifier.input_height.return_value = 48
        self.classifier.classify.return_value = [
            (3, 0.77),
            (4, 0.13),
            (0, 0.02),
            (1, 0.02),
            (2, 0.02),
            (5, 0.02),
            (6, 0.02),
        ]
        self.crop = Mock()
        self.crop.width.return_value = self.crop.height.return_value = 48
        self.crop.format.return_value = 4
        self.crop.to_bytes.return_value = bytes(48 * 48 * 3)
        self.mesh.crop_image.return_value = self.crop
        files = patch.object(driver.Path, "is_file", return_value=True)
        self.files = files.start()
        self.addCleanup(files.stop)

    def start(self):
        self.assertEqual(self.driver.request("model", ROOT.name), ("vision", "ready"))
        self.camera.Camera.assert_called_once_with(640, 480, 4)

    def test_reject_other_model_and_release_on_fault(self):
        self.assertEqual(self.driver.request("model", "../other"), ("vision", "error"))
        self.camera.Camera.assert_not_called()
        self.start()
        self.cam.read.side_effect = OSError("simulated private message")
        self.assertEqual(self.driver.read(), ("vision", "error"))
        self.assertEqual(self.driver.error[0], "OSError")
        self.assertNotIn("simulated", repr(self.driver.error))
        self.cam.close.assert_called_once()
        self.assertIsNone(self.driver.media("@camera", 640, 480))

    def test_freeze_keeps_one_frame_and_no_extra_reads(self):
        self.start()
        self.det.detect.return_value = []
        self.assertEqual(self.driver.read()[0], "frame")
        self.driver.request("freeze", "1")
        self.assertIsNone(self.driver.read())
        self.assertEqual(self.driver.media("@camera", 640, 480)[0:2], (640, 480))
        self.cam.read.assert_called_once()
        self.driver.request("freeze", "0")
        self.assertEqual(self.driver.read()[0], "frame")
        self.driver.close()
        self.driver.close()
        self.cam.close.assert_called_once()

    def test_crop_grayscale_and_display_first_valid_face(self):
        self.start()
        self.nn.YOLOv8.assert_called_once_with(
            model="/root/models/yolov8n_face.mud", dual_buff=False
        )
        self.nn.FaceLandmarks.assert_called_once_with(model="")
        self.nn.Classifier.assert_called_once_with(
            model="/root/models/face_emotion.mud", dual_buff=False
        )
        self.det.detect.return_value = [self.obj] * 3
        self.mesh.crop_image.side_effect = [None, self.crop, self.crop]
        name, data = self.driver.read()
        self.assertEqual(name, "frame")
        self.assertEqual(len(data.splitlines()), 3)
        self.assertIn("10 20 90 95|angry,20|disgust,20|fear,20|happy,770", data)
        self.mesh.crop_image.assert_called_with(
            self.img, 10, 20, 90, 95, self.obj.points, 48, 48, 0.9
        )
        self.crop.to_format.assert_called_with(1)
        self.classifier.classify.assert_called_with(self.crop.to_format.return_value, softmax=True)
        self.assertEqual(self.driver.media("@first", 48, 48)[0:2], (48, 48))
        self.det.detect.return_value = []
        self.driver.read()
        self.assertIsNone(self.driver.media("@first", 48, 48))

    def test_alternate_local_detector_and_reject_bad_scores(self):
        self.files.return_value = False
        self.start()
        self.nn.YOLO11.assert_called_once_with(
            model="/root/models/yolo11s_face.mud", dual_buff=False
        )
        self.classifier.classify.return_value = [(0, 0.1)] * 7
        self.assertEqual(len(self.driver.read()[1].splitlines()), 1)
        self.assertIsNone(self.driver.media("@first", 48, 48))


if __name__ == "__main__":
    unittest.main()
