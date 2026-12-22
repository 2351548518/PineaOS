"""Companion gestures with no physical camera, system locks or network."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
import sys
import unittest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "app")]
from test_buddy import Fixture
import buddy
import buddy_io


class OfflineActions(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        isolated = patch.object(buddy, "STATE", self.base)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.f = Fixture(self.base)
        self.b = self.f.current
        self.addCleanup(self.b.leave)
        self.header = Image.new("RGB", (640, 122))

    def hold(self, x=285, y=65):
        self.assertTrue(self.b.intercept(x, y, True))
        self.f.step(0.8)
        self.assertTrue(self.b.intercept(x, y, False))

    def test_offline_endurance_and_user_input(self):
        self.b.health = Mock(side_effect=AssertionError("offline health poll"))
        self.b.choose("off")
        self.assertEqual(self.f.create().mode, "off")
        self.f.step(60)
        self.assertEqual(self.b.animation(self.f.clock())[0], "blink")
        for pose, _ in buddy.PATS:
            self.f.tap(285, 65)
            self.assertFalse(self.b.opened)
            self.assertEqual(self.b.animation(self.f.clock())[0], pose)
            self.assertTrue(self.b.message)
            self.assertIsNone(self.b.invite)
            self.assertIsNotNone(self.b.picture(self.header))
            self.assertIsNone(self.b.picture(self.header))
            self.f.step(0.46)
            self.assertIsNotNone(self.b.picture(self.header))
        self.hold()
        self.assertEqual(self.b.pose, "hug")
        self.assertFalse(self.b.lens_request)
        self.f.step(7200)
        self.b.picture(self.header)
        self.assertFalse(self.b.message)
        self.assertFalse(self.f.cameras or self.f.replies)
        self.assertFalse((self.base / "buddy-usage.json").exists())

    def test_camera_failure_does_not_drop_a_pat(self):
        for condition in ("busy", "warm", "low", "error"):
            with self.subTest(condition=condition):
                self.b.choose("local")
                self.f.stats.update(
                    celsius=75 if condition == "warm" else 48,
                    available=105 if condition == "low" else 245,
                )
                self.b.make_camera = Mock(
                    side_effect=buddy_io.MediaBusy(self.base / "other")
                    if condition == "busy"
                    else OSError()
                )
                self.f.tap(285, 65)
                msg = self.b.message
                self.f.step(0.12)
                self.assertEqual(self.b.status, condition)
                self.assertTrue(msg)
                self.assertEqual(self.b.message, msg)
                self.assertNotEqual(self.b.animation(self.f.clock())[0], "idle")
                self.hold()
                self.assertEqual(self.b.pose, "hug")
                self.assertFalse(self.b.lens_request)
                self.assertFalse(self.b.opened)
                self.b.choose("off")

    def test_camera_returns_mid_hold_and_new_touches_use_current_mode(self):
        self.b.choose("local")
        self.hold()
        self.assertEqual(self.b.status, "on")
        self.assertEqual(self.b.pose, "hug")
        self.assertFalse(self.b.lens_request)
        self.hold()
        self.assertTrue(self.b.lens_request)
        self.hold(415, 65)
        self.assertFalse(self.b.lens_request)
        self.assertEqual(self.b.mode, "off")
        self.assertTrue(self.f.cameras[0].closed)
        self.f.tap(285, 65)
        self.assertFalse(self.b.opened)
        self.f.tap(415, 65)
        self.assertTrue(self.b.opened)

    def test_cloud_disabled_while_waiting_no_late_frame_or_reply(self):
        self.b.choose("cloud")
        self.f.step()
        self.f.step(0.2, "palm")
        self.assertEqual(len(self.f.replies), 1)
        cam = self.b.sensor
        self.f.tap(417, 65)
        self.f.tap(523, 408)
        self.assertTrue(self.f.replies[0].closed and cam.closed)
        self.assertIsNone(self.b.sensor)
        self.assertIsNone(self.b.pending)
        self.assertEqual(self.b.mode, "off")
        self.b.react("wave", self.f.clock())
        self.f.tap(285, 65)
        self.f.step(7200)
        self.assertEqual(len(self.f.cameras), 1)
        self.assertEqual(len(self.f.replies), 1)
        self.assertEqual(self.b.source, "touch")

    def test_foreign_busy_keeps_taps_and_manual_retry_does_not_steal(self):
        marker = self.base / "foreign"
        marker.write_text("active")
        self.b.choose("local")
        self.b.make_camera = Mock(side_effect=buddy_io.MediaBusy(marker))
        self.f.step()
        self.assertEqual(self.b.status, "busy")
        self.f.tap(285, 65)
        self.f.step(0.45)
        self.assertEqual(self.b.animation(self.f.clock())[0], "tilt")
        self.assertIsNotNone(self.b.picture(self.header))
        self.f.step(20.0)
        self.b.make_camera.assert_called_once()
        self.f.tap(417, 65)
        self.f.tap(116, 410)
        self.f.step()
        self.assertEqual(self.b.make_camera.call_count, 2)
        self.assertEqual(marker.read_text(), "active")
        self.b.make_camera = self.f.camera
        marker.unlink()
        self.f.step(0.46)
        self.assertEqual(self.b.status, "on")
        self.assertFalse(self.f.replies)

    @unittest.skipUnless(sys.platform == "linux", "Needs Linux flock and process-exit semantics")
    def test_real_lease_holder_dies_while_waiting(self):
        import os
        import subprocess

        path = self.base / "busy"

        def lease():
            return buddy_io.MediaLease(path, self.base)

        def camera(now):
            owner = lease()
            owner.acquire()
            cam = self.f.camera(now)
            cam.close = owner.release
            return cam

        self.b.make_camera = camera
        code = """import sys,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from buddy_io import MediaLease
base=Path(sys.argv[2])
m=MediaLease(base/'busy',base)
m.acquire()
print('ready',flush=True)
sys.stdin.read(1)
os._exit(0)"""
        with (
            patch.multiple(buddy, UI=self.base, BUSY=path, MediaLease=lease),
            subprocess.Popen(
                [sys.executable, "-IBc", code, str(ROOT / "app"), str(self.base)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            ) as holder,
        ):
            self.assertEqual(holder.stdout.readline(), b"ready\n")
            self.b.choose("local")
            self.f.step()
            self.f.step(10.1)
            self.assertEqual(self.b.status, "busy")
            self.f.tap(285, 65)
            self.assertEqual(self.b.source, "touch")
            self.assertEqual(path.read_text(), str(holder.pid))
            self.assertEqual(holder.communicate(b"x", timeout=5)[0], b"")
            self.assertTrue(path.exists())
            self.f.step(0.5)
            self.assertEqual(self.b.status, "busy")
            self.f.step(10.0)
            self.assertEqual(self.b.status, "on")
            self.assertEqual(path.read_text(), str(os.getpid()))
            self.b.choose("off")
            self.assertFalse(path.exists())
            self.assertFalse(self.f.replies)


if __name__ == "__main__":
    unittest.main()
