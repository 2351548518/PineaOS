"""Host tests. Fake hardware only. No sensor access or persistent user files."""

import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "app"), str(BASE.parents[1] / "frameworks/PineaSDK/app")]
import sensor_adapter as app


class TestPreview(unittest.TestCase):
    def setUp(self):
        self.pic = Mock()
        self.pic.width.return_value = 640
        self.pic.height.return_value = 480
        self.pic.format.return_value = 0
        self.pic.to_bytes.return_value = bytes(640 * 480 * 3)
        self.cam = Mock()
        self.cam.read.return_value = self.pic
        self.output = Mock()
        self.output.write.return_value = 0
        self.model = Mock()
        self.model.input_width.return_value = 640
        self.model.input_height.return_value = 480
        self.model.labels = ["unknown"]
        self.obj = Obj(x=20, y=30, w=200, h=150, score=0.8, class_id=0, points=[222] * 72)
        self.obj.points[10:14] = [160, 120, 320, 120]
        self.obj.points[22:26] = [160, 360, 320, 360]
        self.model.detect.return_value = [self.obj]
        self.model.recognize.return_value = [self.obj]
        self.pins = Mock()
        self.pins.get_pin_function.return_value = "GPIO"
        self.pins.get_pin_functions.side_effect = lambda pin: ["GPIO", "PWM" + pin[1:]]
        self.pins.set_pin_function.return_value = 0
        factory = Mock(return_value=self.model)
        self.fake = Obj(
            camera=Obj(Camera=Mock(return_value=self.cam)),
            image=Obj(Format=Obj(FMT_RGB888=0), COLOR_GREEN=0),
            nn=Obj(YOLO11=factory, HandLandmarks=factory, FaceRecognizer=factory),
            hid=Obj(
                Hid=Mock(return_value=self.output),
                DeviceType=Obj(DEVICE_TOUCHPAD=2, DEVICE_KEYBOARD=3),
            ),
            pinmap=self.pins,
            pwm=Obj(PWM=Mock(return_value=self.output)),
        )
        patcher = patch.dict(sys.modules, {"maix": self.fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.a = app.SensorAdapter()
        self.addCleanup(self.a.close)
        self.assertEqual(self.a.request("control", "on"), ("control", "blocked"))
        with patch.object(Path, "exists", return_value=False):
            self.assertEqual(self.a.request("model", app.ID), ("vision", "ready"))
        self.assertEqual(self.a.read()[0], "frame")
        self.assertEqual(len(self.a.media("@camera", 640, 480)[2]), 640 * 480 * 3)
        self.fake.hid.Hid.assert_not_called()
        self.fake.pwm.PWM.assert_not_called()
        self.model.save_faces.assert_not_called()
        self.model.load_faces.assert_not_called()

    def test_preview_and_recovery(self):
        self.a.request("freeze", "1")
        self.assertIsNone(self.a.read())
        self.a.request("freeze", "0")
        self.assertEqual(self.a.read()[0], "frame")
        self.cam.read.return_value = None
        self.assertIsNone(self.a.read())
        self.assertIsNone(self.a.read())
        self.assertEqual(self.a.read(), ("vision", "error"))
        self.cam.close.assert_called_once()
        self.assertIsNone(self.a.media("@camera", 640, 480))

    def test_lease(self):
        self.assertEqual(self.a.request("control", "on"), ("control", "enabled"))
        self.a.until = 0.0
        self.a.read()
        self.assertIsNone(self.a.out)
        self.assertEqual(self.a.request("control", "on"), ("control", "enabled"))
        self.a.request("freeze", "1")
        self.assertIsNone(self.a.out)
        self.assertEqual(self.a.request("control", "on"), ("control", "blocked"))

    def test_tracking_limits(self):
        self.assertEqual(self.a.request("control", "on"), ("control", "enabled"))
        ctrl = self.a.out
        for _ in range(40):
            ctrl.last -= 0.1
            self.a.read()
        for pos in ctrl.center:
            self.assertTrue(5 <= pos <= 95)
        self.assertGreater(ctrl.center[0], 50)
        pos = ctrl.center.copy()
        self.model.detect.return_value = []
        self.a.read()
        self.assertEqual(ctrl.center, pos)
        self.a.close()
        self.assertEqual(self.output.disable.call_count, 2)
        self.assertEqual(self.pins.set_pin_function.call_count, 4)


if __name__ == "__main__":
    unittest.main()
