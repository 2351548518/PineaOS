from pathlib import Path
import sys
from unittest.mock import patch, Mock
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main, session


class Switch(unittest.TestCase):
    def setUp(self):
        self.host = main.Host.__new__(main.Host)
        d = self.host
        d.page = 0
        d.standby = session.Standby()
        d.index = {
            "benchmark": {"id": "benchmark", "managed": True},
            "camera": {"id": "camera", "managed": False},
            "imu_ahrs": {"id": "imu_ahrs", "managed": True},
            "face_landmarks": {"id": "face_landmarks", "managed": True},
        }
        d.ui = Mock(settings=False)
        d.paint = Mock()
        d.hosted = Mock()
        d.handoff = Mock()
        d.home = Mock()
        d.confirm = None
        d.error = False
        p = patch.object(main, "verified", return_value=True)
        self.verify = p.start()
        self.addCleanup(p.stop)
        runtime = patch.object(session, "sdk_ready", return_value=False)
        self.runtime = runtime.start()
        self.addCleanup(runtime.stop)

    def test_installed_sdk_never_bypasses_dispatch(self):
        self.runtime.return_value = True
        h = self.host
        h.warning = Mock()
        for key in ("camera", "face_landmarks", "benchmark"):
            h.index[key]["managed"] = True
            for hold in (False, True):
                h.hosted.reset_mock()
                h.choose(key, exclusive=hold)
                h.hosted.assert_called_once_with(h.index[key])
        h.index["camera"]["managed"] = False
        h.choose("camera", exclusive=True)
        h.warning.assert_called_once_with(h.index["camera"])
        h.handoff.assert_not_called()

    def test_client_and_long_press(self):
        h = self.host
        h.choose("benchmark")
        h.hosted.assert_called_once_with(h.index["benchmark"])
        h.choose("benchmark", exclusive=True)
        h.handoff.assert_called_once_with(dict(h.index["benchmark"], managed=False, compat=True))
        h.hosted.assert_called_once()
        self.assertIsNone(h.confirm)

    def test_release_dispatches_once_without_an_intermediate_page(self):
        h = self.host
        h.ui.tap.return_value = "benchmark"
        h.released(245, 180, 0, 0, 0.1)
        h.hosted.assert_called_once_with(h.index["benchmark"])
        h.handoff.assert_not_called()
        self.assertIsNone(h.confirm)
        h.released(245, 180, 0, 0, 0.85)
        h.hosted.assert_called_once()
        h.handoff.assert_called_once_with(dict(h.index["benchmark"], managed=False, compat=True))
        self.assertIsNone(h.confirm)

    def test_releasing_outside_icon_cancels_launch(self):
        h = self.host
        h.home_image = Mock()
        h.ui.tap.return_value = "benchmark"
        h.ui.target_at.return_value = None
        h.released(245, 180, -27, 0, 0.1)
        h.ui.tap.assert_called_once_with(245, 180)
        h.ui.target_at.assert_called_once_with(218, 180)
        h.hosted.assert_not_called()
        h.handoff.assert_not_called()
        h.paint.assert_called_once_with(h.home_image)
        self.assertIsNone(h.confirm)

    def test_unavailable_surface_opens_compatible_app_on_first_tap(self):
        h = self.host
        with patch("camera_surface.available", return_value=False):
            h.choose("camera")
        h.handoff.assert_called_once()
        self.assertEqual(h.handoff.call_args.args[0]["id"], "camera")
        h.hosted.assert_not_called()
        self.assertIsNone(h.confirm)

    def test_changed_managed_version_warns_until_explicit_long_press(self):
        h = self.host
        h.warning = Mock()
        self.verify.return_value = False
        h.choose("benchmark")
        h.hosted.assert_not_called()
        h.handoff.assert_not_called()
        h.warning.assert_called_once_with(h.index["benchmark"])
        self.assertIsNone(h.confirm)
        h.choose("benchmark", exclusive=True)
        h.handoff.assert_called_once_with(dict(h.index["benchmark"], managed=False, compat=True))
        h.hosted.assert_not_called()

    def test_verified_trial_starts_directly(self):
        h = self.host
        h.choose("face_landmarks")
        h.hosted.assert_called_once_with(h.index["face_landmarks"])
        h.handoff.assert_not_called()
        self.assertIsNone(h.confirm)

    def test_low_memory_is_an_error_without_an_application_switch(self):
        h = self.host
        from types import SimpleNamespace

        maix = SimpleNamespace(sys=Mock())
        maix.sys.memory_info.return_value = {"hw_total": 1024**3}
        with patch.dict(sys.modules, {"maix": maix}), patch.object(main, "update_status"):
            for key in ("local_chat", "local_vlm", "speech", "image_generation"):
                with self.subTest(app=key):
                    h.error = False
                    item = h.index[key] = dict(id=key, name=key, managed=False)
                    h.choose(key)
                    self.assertTrue(h.error)
                    self.assertIsNone(h.confirm)
                    args = h.ui.transition.call_args.args
                    self.assertEqual(args[:2], (item, "error"))
                    self.assertIn("4 GiB", args[2])
                    h.paint.assert_called_with(h.ui.transition.return_value)
                    h.hosted.assert_not_called()
                    h.handoff.assert_not_called()

    def test_motion_sensor_verified(self):
        self.host.choose("imu_ahrs")
        self.host.hosted.assert_called_once()
        self.assertIn("imu_ahrs", session.ALLOWED)

    def test_modes_preserve_parked_chat(self):
        import tempfile

        h = self.host
        h.standby = session.Standby()
        h.ui.warm = True
        h.ui.light = False
        saved = h.standby.paused = Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(main, "STATE", Path(tmp)):
            for mode in ("light", "cold", "full"):
                h.choose("@warm")
                self.assertEqual((Path(tmp) / "light").exists(), mode == "light")
                self.assertEqual((Path(tmp) / "cold").exists(), mode == "cold")
                self.assertEqual(h.ui.warm, mode != "cold")
                self.assertIs(saved, h.standby.paused)
            saved.close.assert_not_called()

    def test_touch_gate(self):
        touch = Mock()
        touch.read.side_effect = [(302, 301, 1), (302, 301, 1), (301, 302, 0), (48, 52, 1)]
        gate = main.Gate(touch)
        self.assertFalse(gate.read()[2])
        gate.enabled = True
        self.assertFalse(gate.read()[2])
        self.assertFalse(gate.read()[2])
        self.assertEqual(gate.read(), (48, 52, 1))

    def test_allowlist(self):
        self.assertFalse(session.verified("../../bin"))
        self.assertFalse(session.verified("settings"))
        for sha in session.EXPERIMENTAL.values():
            self.assertEqual(len(bytes.fromhex(sha)), 32)


if __name__ == "__main__":
    unittest.main()
