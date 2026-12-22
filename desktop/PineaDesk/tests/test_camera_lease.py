"""Camera handoff and companion contention. No devices or live marker paths."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
import buddy
import buddy_io as bio
import main
import session
import test_camera_release as release26


class CaptureHandoff(unittest.TestCase):
    def test_policy_is_narrow_and_never_overlaps_two_capture_clients(self):
        names = session.CAPTURE_CLIENTS
        self.assertTrue(
            names <= session.SDK_PAGES & session.SDK_REPLACED & session.RESOURCE_CLIENTS
        )
        self.assertTrue({"camera", "gesture_classifier", "tracker_counter", "detector"} <= names)
        for name in names:
            self.assertTrue(session.capture_client(name))
            self.assertFalse(session.can_overlap_capture(name))
        for name in (
            "face_tracking",
            "usb_hand_ctrl",
            "usb_pose_mario",
            "desktop_monitor",
            "line_tracking",
            "find_blobs",
            "self_learn_tracker",
            "self_learn_classifier",
            "http_file_browser",
            "map_omni_cam2",
            "settings",
            "photos",
            "minicpm_go",
            "rtsp_stream",
            "thermal_camera",
            "scan_qrcode",
            "future_client",
        ):
            self.assertFalse(session.capture_client(name))
            self.assertFalse(session.can_overlap_capture(name))
            client = session.Session(name)
            client.back_supported = True
            client.request_stop()
            with self.assertRaises(RuntimeError):
                client.retire_camera(True)

    def test_without_sdk_handshake_remains_synchronous(self):
        for name in session.CAPTURE_CLIENTS - {"camera"}:
            s = session.Session(name)
            s.request_stop()
            self.assertIsNone(s.retire_camera(True))
            self.assertFalse(s.detached)

    def test_vision_to_camera_waits_for_exit_and_never_opens_buddy(self):
        # Reuse the real socket, event-delayed waitpid and host fixture.
        case = release26.CameraRelease()
        self.addCleanup(case.doCleanups)
        case.setUp()
        s, h = case.s, case.h
        s.app_id = "detector"
        s.ready = False
        s.frames = 0
        for op in (b"I", b"V"):
            case.peer.sendall(op)
            self.assertTrue(s.step(None, None))
            self.assertEqual(case.peer.recv(8), b"K")
        self.assertTrue(s.back_supported)
        s.frames = 1
        h.ui.warm = True
        h.app.need_exit.return_value = True
        h._hosted(dict(id="detector", managed=True))
        self.assertTrue(h.camera_busy())
        self.assertTrue(s.detached)
        self.assertFalse(h.wait_lift)
        h.standby.maintain.assert_called_with(True)
        h.buddy = Mock(lens_request=False, opened=False)
        h.band = Mock(return_value=None)
        h.companion_tick()
        h.buddy.tick.assert_not_called()
        h.touch.read.reset_mock()
        h.scanout.reset_mock()
        for op in (b"R", b"T", b"A", b"Z"):
            case.peer.sendall(op)
            self.assertEqual(case.peer.recv(8), b"X")
        h.touch.read.assert_not_called()
        h.scanout.assert_not_called()
        case.peer.sendall(b"E")
        self.assertTrue(case.reaping.wait(1))
        self.assertTrue(h.camera_busy())
        h.companion_tick()
        h.buddy.tick.assert_not_called()

        def release():
            h.hosted.assert_not_called()
            case.exit.set()
            return (0, 0, False)

        h.touch.read.side_effect = release
        h.app.need_exit.return_value = False
        with patch.object(main, "verified", return_value=True):
            h.choose("camera")
        self.assertFalse(h.camera_busy())
        h.hosted.assert_called_once_with(h.index["camera"])
        h.buddy.tick.assert_not_called()
        case.proc.wait.assert_called_once()
        case.proc.terminate.assert_not_called()
        case.mapping.close.assert_called_once()


class Contention(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = self.base = Path(tmp.name)
        state = patch.object(buddy, "STATE", base)
        state.start()
        self.addCleanup(state.stop)
        self.now = 200.0
        self.stats = {"celsius": 41, "available": 216}
        self.block = base / "busy"
        self.lease = bio.MediaLease(self.block, base)

        def open_camera(now):
            self.lease.acquire()
            return Mock(ready=True, poll=Mock(return_value=None), close=self.lease.release)

        self.open = Mock(side_effect=open_camera)
        self.health = Mock(return_value=self.stats)
        self.pet = buddy.Buddy(base, camera=self.open, health=self.health, clock=lambda: self.now)
        self.addCleanup(self.pet.leave)
        self.pet.choose("local")

    def step(self, seconds=0.45):
        self.now += seconds
        self.pet.tick()

    def test_foreign_lease_is_not_a_sensor_error(self):
        self.block.write_text("123")
        for _ in range(24):
            self.step()
        self.assertEqual(self.pet.status, "busy")
        self.assertEqual(self.pet.failures, 0)
        self.assertEqual(self.open.call_count, 1)
        self.assertEqual(self.health.call_count, 1)
        self.assertEqual(self.block.read_text(), "123")
        self.block.unlink()
        self.step()
        self.assertEqual(self.pet.status, "on")
        self.assertEqual(self.open.call_count, 2)
        self.assertEqual(self.health.call_count, 2)
        self.pet.leave()
        self.assertFalse(self.block.exists())

    def test_release_rechecks_pause_and_memory_before_restart(self):
        pause = self.base / "buddy-pause"
        self.block.touch()
        self.step()
        pause.touch()
        self.block.unlink()
        self.step()
        self.assertIsNone(self.pet.sensor)
        self.assertEqual(self.pet.status, "busy")
        self.stats["available"] = 100
        pause.unlink()
        self.step()
        self.assertEqual(self.pet.status, "low")
        self.assertEqual(self.open.call_count, 1)
        self.stats["available"] = 233
        self.step(5.1)
        self.assertEqual(self.pet.status, "on")
        self.assertEqual(self.open.call_count, 2)

    def test_no_reopen_when_switched_off_while_waiting(self):
        self.block.touch()
        self.step()
        self.pet.choose("off")
        self.assertTrue(self.block.exists())
        self.block.unlink()
        self.step(60)
        self.assertEqual(self.open.call_count, 1)
        self.assertIsNone(self.pet.sensor)
        self.assertEqual(self.pet.status, "off")


if __name__ == "__main__":
    unittest.main()
