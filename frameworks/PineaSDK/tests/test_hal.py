"""No hardware access. Run in checkout tests/ or beside staged sdk/ and camera/."""

from pathlib import Path
from types import SimpleNamespace as NS
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
STAGED = (HERE / "sdk").is_dir()
SDK = HERE / "sdk" if STAGED else HERE.parent / "app"
CAMERA = HERE / "camera" if STAGED else HERE.parents[2] / "apps/camera/app"
sys.path[:0] = [str(SDK), str(CAMERA)]
import pinea_hal
from pinea_hal import camera, device, models, npu, sensors
from pinea_vision import VisionAdapter
from pinea_tools import Tool
from capture_adapter import CaptureAdapter


class HardwareLifecycle(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.leases = []

        def grant(*resources):
            self.events.append(resources)
            lease = object()
            self.leases.append(lease)
            return lease

        def release(lease):
            self.leases.remove(lease)
            self.events.append("release")

        self.primary = Mock()
        self.primary.get_sensor_size.return_value = (2560, 1440)
        self.primary.width.return_value = 1920
        self.primary.height.return_value = 1080
        self.primary.close.side_effect = lambda: self.events.append("close")
        self.preview = self.primary.add_channel.return_value
        self.preview.close.side_effect = lambda: self.events.append("preview closed")
        self.driver = Mock()
        self.driver.Camera.side_effect = (
            lambda *a, **kw: self.events.append("camera") or self.primary
        )
        self.nn = Mock()
        detector = Mock(labels=["example"])
        self.nn.HandLandmarks.side_effect = lambda **kw: self.events.append("model") or detector
        self.acquire = Mock(side_effect=grant)
        self.release = Mock(side_effect=release)
        maix = NS(nn=self.nn, camera=self.driver, image=Mock())
        for p in (
            patch.object(device, "acquire", self.acquire),
            patch.object(device, "release", self.release),
            patch.dict(sys.modules, {"maix": maix}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.assertFalse(self.leases, "Resource leak")

    def test_independent_camera_order_and_double_close(self):
        app = CaptureAdapter()
        self.assertEqual(app.request("model", "camera"), ("vision", "ready"))
        app.close()
        app.close()
        self.assertEqual(self.events, [("camera",), "camera", "preview closed", "close", "release"])

    def test_partial_camera_open_rolls_back(self):
        self.primary.add_channel.side_effect = OSError
        app = CaptureAdapter()
        self.assertEqual(app.request("model", "camera"), ("vision", "error"))
        app.close()
        self.assertEqual(self.events, [("camera",), "camera", "close", "release"])

    def test_capture_denied_without_isp(self):
        self.acquire.side_effect = OSError
        app = CaptureAdapter()
        self.assertEqual(app.request("model", "camera"), ("vision", "error"))
        self.driver.Camera.assert_not_called()
        self.release.assert_not_called()

    def test_preview_error_closes_both_channels(self):
        app = CaptureAdapter()
        app.request("model", "camera")
        self.preview.read.side_effect = TimeoutError
        self.preview.close.side_effect = OSError
        self.assertEqual(app.read(), ("vision", "error"))
        self.assertEqual(self.events, [("camera",), "camera", "close", "release"])

    def test_vision_only_whitelisted_model_and_valid_thresholds(self):
        app = VisionAdapter()
        for name in (
            "hands ../file 0 1 0",
            "hands hand_landmarks 0 nan 0",
            "hands hand_landmarks 0 0",
            "hands yolo11s_pose 0 0 0",
        ):
            self.assertEqual(app.request("model", name), ("vision", "error"))
        self.acquire.assert_not_called()
        self.nn.HandLandmarks.assert_not_called()
        self.assertRaises(ValueError, npu.load_model, self.nn, "hands", "/tmp/other.mud")

    def test_vision_lease_precedes_model_and_camera(self):
        app = VisionAdapter()
        self.assertEqual(app.request("model", "hands hand_landmarks 0 1 0"), ("vision", "ready"))
        self.nn.HandLandmarks.assert_called_once_with(model=models.model_path("hand_landmarks"))
        app.close()
        self.assertEqual(self.events, [("camera", "npu"), "model", "camera", "close", "release"])

    def test_vision_init_error_releases(self):
        self.nn.HandLandmarks.side_effect = RuntimeError()
        app = VisionAdapter()
        self.assertEqual(app.request("model", "hands hand_landmarks 0 1 0"), ("vision", "error"))
        self.assertEqual(self.events, [("camera", "npu"), "release"])

    def test_non_camera_inference_releases_on_failure(self):
        with self.assertRaises(ValueError):
            with npu.compute("microphone"):
                raise ValueError
        self.assertEqual(self.events, [("npu", "microphone"), "release"])

    def test_utility_preview_start_failure_and_retry(self):
        app = Tool()
        with patch.object(self.driver, "Camera", side_effect=OSError):
            self.assertRaises(OSError, app.preview, "", "")
        app.preview("", "")
        app.end_camera()
        app.end_camera()
        self.assertEqual(
            self.events, [("camera",), "release", ("camera",), "camera", "close", "release"]
        )

    def test_sensor_overlay_lease_follows_mode(self):
        class Scope(sensors.SensorScope):
            TOF = ENHANCED = NIGHT = False
            MODE_COUNT = 2

        scope = Scope()
        with patch.object(self.driver, "Camera", side_effect=OSError):
            self.assertEqual(scope._change("sensor", "mode")[0], "note")
            self.assertEqual(scope.mode, 0)
        scope._change("sensor", "mode")
        scope._change("sensor", "mode")
        scope.close()
        self.assertEqual(
            self.events, [("camera",), "release", ("camera",), "camera", "close", "release"]
        )

    def test_installed_module_set(self):
        files = list(pinea_hal.MODULES.values())
        self.assertEqual(len(files), len({Path(p).name for p in files}))
        if STAGED:
            for name in files:
                self.assertTrue((SDK / Path(name).name).is_file())
        else:
            staging = runpy.run_path(str(HERE.parent / "tools/assemble.py"))
            self.assertEqual(tuple(files), staging["HAL_FILES"])
            self.assertIn("pinea_hal.py", staging["SDK_MODULES"])
        self.assertIs(pinea_hal.camera, camera)


if __name__ == "__main__":
    unittest.main()
