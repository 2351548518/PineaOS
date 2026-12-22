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

    def test_absolute_coordinates_and_four_largest_faces(self):
        self.start()
        self.nn.YOLO11.assert_called_once_with(
            model="/root/models/yolo11s_face.mud", dual_buff=False
        )
        self.nn.FaceLandmarks.assert_called_once_with(model="/root/models/face_landmarks.mud")
        self.det.detect.return_value = [self.obj] * 7
        self.mesh.detect.return_value = NS(
            points=list(range(956)), points_z=list(range(-100, 378)), valid=True
        )
        name, data = self.driver.read()
        self.assertEqual(name, "frame")
        self.det.detect.assert_called_once_with(self.img, conf_th=0.5, iou_th=0.45, sort=1)
        self.assertEqual(self.mesh.crop_image.call_count, 4)
        self.mesh.detect.assert_called_with(self.mesh.crop_image.return_value, 0.5, True, False)
        rows = data.splitlines()
        self.assertEqual(len(rows), 5)
        xy, z = rows[1].split("|")
        self.assertEqual(len(xy.split()), 956)
        self.assertEqual(len(z.split()), 478)
        self.assertEqual(z.split()[0], "-100")

    def test_skip_failed_crops_and_truncated_faces(self):
        self.start()
        self.det.detect.return_value = [self.obj] * 3
        self.mesh.crop_image.side_effect = [None, object(), object()]
        self.mesh.detect.side_effect = [
            NS(valid=False),
            NS(valid=True, points=[1, 2], points_z=[3]),
        ]
        name, data = self.driver.read()
        self.assertEqual(name, "frame")
        self.assertEqual(len(data.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
