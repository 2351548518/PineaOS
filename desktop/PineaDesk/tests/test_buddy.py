"""Offline desktop companion tests. All input, time, media leases and replies are isolated."""

from pathlib import Path
from datetime import datetime
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy
import buddy_io as bio


class Clock:
    def __init__(self):
        self.now = 1710000000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeCamera:
    def __init__(self):
        self.ready = True
        self.sock = Mock()
        self.closed = False
        self.next = None

    def poll(self, now):
        if self.closed:
            raise AssertionError("poll after camera shutdown")
        event, self.next = self.next, None
        if isinstance(event, BaseException):
            raise event
        return event

    def close(self):
        self.closed = True


class FakeReply:
    def __init__(self, event, now):
        self.event = event
        self.line = None
        self.closed = False

    def poll(self, now):
        if self.closed:
            raise AssertionError("poll after reply shutdown")
        if isinstance(self.line, BaseException):
            raise self.line
        return self.line

    def close(self):
        self.closed = True


class Fixture:
    """All production Buddy logic runs unchanged. Never construct the device classes."""

    def __init__(self, path):
        self.base = path
        self.clock = Clock()
        self.stats = dict(available=246, celsius=49)
        self.cameras = []
        self.replies = []
        self.current = self.create()

    def camera(self, now):
        cam = FakeCamera()
        self.cameras.append(cam)
        return cam

    def reply(self, event, now):
        response = FakeReply(event["event"], now)
        response.packet = event
        self.replies.append(response)
        return response

    def create(self):
        b = buddy.Buddy(
            self.base,
            camera=self.camera,
            reply=self.reply,
            clock=self.clock,
            health=lambda: dict(self.stats),
        )
        b.budget.clock = self.clock
        return b

    def step(self, seconds=0, event=None):
        self.clock.advance(seconds)
        if event is not None:
            self.current.sensor.next = event
        self.current.tick()

    def tap(self, x, y):
        if not self.current.intercept(x, y, 1):
            raise AssertionError("missing down")
        self.clock.advance(0.1)
        if not self.current.intercept(x, y, 0):
            raise AssertionError("missing up")


class BuddyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        isolated = patch.object(buddy, "STATE", self.base)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.f = Fixture(self.base)
        self.b = self.f.current
        self.addCleanup(self.b.leave)

    def start(self, mode="cloud"):
        self.b.choose(mode)
        self.f.step()
        self.assertEqual(self.b.status, "on")
        return self.b.sensor

    def test_disabled_and_malformed_preferences_stay_quiet(self):
        self.f.step(999)
        self.assertEqual(self.f.cameras, [])
        for raw in [
            b"not json",
            b"1",
            b'{"mode":"yes"}',
            b'{"mode":true}',
            b'["cloud"]',
            b' ' * 4097,
        ]:
            self.b.config.write_bytes(raw)
            restored = self.f.create()
            self.f.clock.advance(3)
            restored.tick()
            self.assertEqual(restored.mode, "off")
        self.assertEqual(self.f.cameras, [])

    def test_menu_drag_and_host_interlock(self):
        self.assertFalse(self.b.intercept(104, 173, 1))
        self.assertFalse(self.b.intercept(104, 173, 0))
        self.assertTrue(self.b.intercept(412, 65, 1))
        self.assertTrue(self.b.intercept(415, 211, 1))
        self.assertTrue(self.b.intercept(412, 65, 0))
        self.assertFalse(self.b.opened)
        self.f.tap(282, 62)
        self.assertFalse(self.b.opened)
        self.assertEqual(self.b.source, "touch")
        self.f.tap(410, 64)
        self.assertTrue(self.b.opened)
        self.f.tap(100, 194)  # unused modal area must never start an app
        self.assertTrue(self.b.opened)
        self.f.tap(126, 404)
        self.f.step()
        self.assertEqual(self.b.mode, "local")
        self.assertEqual(self.f.create().mode, "local")
        self.f.tap(410, 64)
        self.f.tap(322, 404)
        self.assertEqual(self.f.create().mode, "cloud")
        self.assertEqual(len(self.f.cameras), 1)
        self.f.tap(410, 64)
        self.f.tap(562, 68)
        self.assertFalse(self.b.opened)
        self.f.tap(410, 64)
        self.f.tap(515, 404)
        self.assertTrue(self.f.cameras[0].closed)
        self.assertEqual(self.f.create().mode, "off")

    def test_long_press_lift_between_two_samples(self):
        cam = self.start()
        self.assertTrue(self.b.intercept(410, 64, 1))
        self.f.clock.advance(0.71)
        self.assertTrue(self.b.intercept(0, 0, 0))
        self.assertTrue(cam.closed)
        self.assertFalse(self.b.opened)
        self.assertEqual(self.b.mode, "off")

    def test_long_press_releases_once_and_does_not_reactivate(self):
        cam = self.start()
        self.f.step(1, "palm")
        self.assertTrue(self.b.intercept(410, 64, 1))
        self.f.clock.advance(0.75)
        self.assertTrue(self.b.intercept(410, 64, 1))
        self.assertEqual((self.b.mode, self.b.status), ("off", "off"))
        self.assertTrue(cam.closed and self.f.replies[0].closed)
        self.assertTrue(self.b.intercept(410, 64, 0))
        self.assertFalse(self.b.opened)
        self.f.step(5400)
        self.assertEqual(len(self.f.cameras), 1)
        self.assertEqual(self.f.create().mode, "off")

    def test_face_stays_local_gesture_and_reward_are_deduplicated(self):
        self.start()
        self.f.step(15, "face")
        self.assertEqual(self.b.message, buddy.LOCAL["face"])
        self.assertEqual(self.b.invite[0], "fist")
        self.f.step(0.15, "smile")  # let the invitation finish
        self.f.step(0.15, "unrecognized")
        self.assertEqual(self.f.replies, [])
        self.assertEqual(self.b.budget.remaining(), 120)
        self.f.step(0.2, "fist")
        self.assertIn("碰拳", self.b.message)
        self.assertIsNone(self.b.invite)
        expire = self.b.expire
        self.f.step(1.3, "fist")
        self.assertEqual(self.b.expire, expire)
        self.f.step(60, "fist")
        self.assertEqual([a.event for a in self.f.replies], ["fist"])
        self.assertEqual(bio.read(self.base / "buddy-points.json"), {"total": 1})
        self.f.step(64, "palm")
        self.assertEqual(bio.read(self.base / "buddy-points.json"), {"total": 2})
        self.assertFalse((self.base / "pet.json").exists())

    def test_startup_clutter_and_stationary_object_do_not_spam(self):
        self.start()
        self.f.step(0.4, "keyboard")
        self.assertFalse(self.f.replies)
        expiry = self.b.expire
        self.f.step(59, "keyboard")
        self.assertEqual(self.b.expire, expiry)
        self.f.step(2, "keyboard")
        self.assertEqual(len(self.f.replies), 1)
        self.f.step(61, "keyboard")
        self.assertEqual(len(self.f.replies), 1)
        self.f.step(841, "keyboard")
        self.assertEqual(len(self.f.replies), 2)

    def test_local_only_and_touch_feedback(self):
        self.start("local")
        self.f.tap(282, 62)
        self.assertEqual(self.b.invite[0], "palm")
        self.f.step(0.4, "palm")
        self.assertIsNone(self.b.invite)
        self.f.step(65, "book")
        self.assertEqual(self.f.replies, [])
        self.assertFalse((self.base / "buddy-usage.json").exists())
        self.f.tap(410, 64)
        self.f.step(90, "wave")
        self.assertNotEqual(self.b.message, buddy.LOCAL["wave"])

    def test_preview_only_on_ready_panel_and_never_a_render_cache_key(self):
        cam = self.start("local")
        cam.preview_id = 0
        cam.preview = None
        cam.set_preview = Mock()
        screen = Image.new("RGB", (640, 480))
        self.f.step(0.1)
        cam.set_preview.assert_not_called()
        self.f.tap(410, 64)
        self.f.step(0.1)
        self.f.step(0.1)
        cam.set_preview.assert_called_once_with(True)
        empty = self.b.picture(screen)
        cam.preview = bytes([247, 29, 200]) * (192 * 144)
        cam.preview_id += 1
        fresh = self.b.picture(screen)
        self.assertNotEqual(empty.getpixel((112, 140)), fresh.getpixel((112, 140)))
        self.assertEqual(fresh.getpixel((112, 140)), (247, 29, 200))
        self.assertNotIn(cam.preview, self.b.last_frame)
        self.assertIsNone(self.b.picture(screen))
        self.f.step(1.6)
        self.assertEqual(empty.tobytes(), self.b.picture(screen).tobytes())
        self.f.tap(562, 68)
        self.f.step(0.1)
        cam.set_preview.assert_called_with(False)
        self.assertEqual(cam.set_preview.call_count, 2)
        home = self.b.picture(screen)
        self.assertEqual(home.getpixel((112, 140)), screen.getpixel((112, 140)))

    def test_panel_before_camera_ready_and_hardware_dismiss(self):
        cam = FakeCamera()
        cam.ready = False
        cam.set_preview = Mock()
        self.b.make_camera = lambda t: cam
        self.b.choose("local")
        self.b.choose("open")
        self.f.step(0.1)
        cam.set_preview.assert_not_called()
        cam.ready = True
        self.f.step(0.1)
        cam.set_preview.assert_called_once_with(True)
        self.b.opened = False  # Func on the host can close the panel directly
        self.f.step(0.1)
        cam.set_preview.assert_called_with(False)
        self.b.leave()
        self.assertFalse(self.b.previewing)

    def test_hand_presence_expires_and_gestures_remain_local_in_panel(self):
        cam = self.start()
        screen = Image.new("RGB", (640, 480))
        self.f.tap(410, 64)
        empty = self.b.picture(screen)
        cam.hand = "partial"
        cam.hand_at = self.f.clock()
        self.assertNotEqual(empty.tobytes(), self.b.picture(screen).tobytes())
        self.f.step(0.9)
        self.assertEqual(empty.tobytes(), self.b.picture(screen).tobytes())
        cam.hand = "palm"
        cam.hand_at = self.f.clock()
        self.f.step(0.05, "palm")
        self.assertNotEqual(empty.tobytes(), self.b.picture(screen).tobytes())
        self.f.tap(562, 68)
        self.assertEqual(self.b.message, buddy.LOCAL["palm"])
        self.assertFalse(self.f.replies)
        self.assertFalse((self.base / "buddy-points.json").exists())
        self.f.step(1.2)
        self.f.tap(282, 62)
        self.assertIsNotNone(self.b.invite)

    def test_tap_replays_held_gesture_without_map_or_additional_reward(self):
        cam = self.start()
        self.f.step(0.5, "wave")
        cam.hand = "palm"
        cam.hand_at = self.f.clock()
        self.f.tap(282, 62)
        self.assertIsNone(self.b.invite)
        self.assertIn("接住", self.b.message)
        cam.hand = "thumb"
        self.f.tap(282, 62)
        self.assertEqual(self.b.message, buddy.LOCAL["thumb"])
        self.assertEqual(len(self.f.replies), 1)
        self.assertEqual(self.b.budget.remaining(), 119)
        self.assertEqual(bio.read(self.base / "buddy-points.json"), {"total": 1})
        self.f.step(121)
        self.f.tap(282, 62)
        cam.hand = "palm"
        cam.hand_at = self.f.clock()
        self.f.step(0.05)  # Already latched in the model, no event arrives
        self.assertIn("接住", self.b.message)
        self.assertIsNone(self.b.invite)
        self.assertEqual(bio.read(self.base / "buddy-points.json"), {"total": 1})
        self.assertEqual(len(self.f.replies), 1)

    def test_repeated_gesture_and_invited_response(self):
        self.start("local")
        self.f.step(0.2, "palm")
        self.f.tap(282, 62)
        self.f.step(0.2, "palm")
        self.assertIn("接住", self.b.message)
        self.assertIsNone(self.b.invite)
        self.f.step(0.2, "thumb")
        first = self.b.expire
        self.f.step(2.1, "thumb")
        self.assertGreater(self.b.expire, first)

    def test_wave_label_survives_following_frames_at_50_ms(self):
        cam = self.start("local")
        base = Image.new("RGB", (640, 480))
        self.f.step(0.05, "wave")
        first = self.b.picture(base).crop((331, 47, 535, 105)).tobytes()
        frames = 0
        for i in range(20):
            cam.hand = ("palm", "partial", "hand", "")[i % 4]
            cam.hand_at = self.f.clock()
            self.f.step(0.05, ("palm", "smile")[i] if i < 2 else None)
            self.assertEqual(self.b.displayed_hand(self.f.clock()), "wave")
            pic = self.b.picture(base)
            if pic is not None:
                frames += 1
                self.assertEqual(pic.crop((331, 47, 535, 105)).tobytes(), first)
        self.assertGreater(frames, 2)
        self.assertEqual(self.b.message, buddy.LOCAL["wave"])
        cam.hand = "hand"
        cam.hand_at = self.f.clock()
        self.f.step(0.2)
        self.assertEqual(self.b.displayed_hand(self.f.clock()), "hand")

    def test_consecutive_waves_share_one_request_and_reward(self):
        self.start()
        self.f.step(0.05, "wave")
        initial = self.b.jump
        self.f.step(0.05, "wave")  # duplicate
        self.assertEqual((self.b.waves, self.b.jump), (1, initial))
        self.f.step(0.3, "wave")
        self.assertFalse(self.f.replies[0].closed)
        self.f.replies[0].line = "瞧，我也在挥小爪呢！"
        self.f.step(0.35, "wave")
        self.assertEqual(self.b.waves, 3)
        self.assertGreater(self.b.jump, initial + 0.6)
        self.assertEqual(len(self.f.replies), 1)
        self.assertEqual(self.b.budget.remaining(), 119)
        self.assertEqual(bio.read(self.base / "buddy-points.json"), {"total": 1})
        self.f.step(0.95)
        self.assertEqual(self.b.source, "local")
        self.f.step(0.2)
        self.assertEqual(self.b.message, self.f.replies[0].line)
        self.f.step(0.4, "wave")
        self.assertEqual(self.b.waves, 1)
        self.assertEqual(len(self.f.replies), 1)

    def test_waves_in_panel_return_and_reset_without_cloud_or_points(self):
        cam = self.start()
        base = Image.new("RGB", (640, 480))
        self.f.tap(410, 64)
        self.f.step(0.05, "wave")
        initial = self.b.picture(base)
        cam.hand = "palm"
        cam.hand_at = self.f.clock()
        self.f.step(0.05, "palm")
        self.assertIsNone(self.b.picture(base))
        self.f.step(0.30, "wave")
        again = self.b.picture(base)
        self.assertNotEqual(initial.tobytes(), again.tobytes())
        self.assertEqual(self.b.waves, 2)
        self.f.tap(562, 68)
        self.assertEqual(self.b.message, buddy.LOCAL["wave"])
        self.assertEqual(self.b.waves, 2)
        self.assertFalse(self.f.replies)
        self.assertFalse((self.base / "buddy-points.json").exists())
        self.b.choose("local")
        self.assertEqual(self.b.waves, 0)
        self.f.step(0.05, "wave")
        self.b.leave()
        self.assertEqual(self.b.displayed_hand(self.f.clock()), "")
        self.assertEqual(self.b.waves, 0)

    def test_wave_yields_to_a_different_deliberate_gesture(self):
        cam = self.start("local")
        self.f.step(0.05, "wave")
        cam.hand = "victory"
        cam.hand_at = self.f.clock()
        self.f.step(0.1, "victory")
        self.assertEqual(self.b.message, buddy.LOCAL["victory"])
        self.assertEqual(self.b.displayed_hand(self.f.clock()), "victory")
        self.f.step(0.35, "wave")
        self.assertEqual(self.b.waves, 1)

    def test_reply_delay_expiry_and_static_frame_reuse(self):
        self.start()
        screen = Image.new("RGB", (640, 480))
        self.f.step(0.1, "wave")
        local = self.b.picture(screen)
        self.assertIsNotNone(local)
        self.assertIsNone(self.b.picture(screen))
        self.f.replies[0].line = "我也摇摇小尾巴！"
        self.f.step(0.25)
        self.assertTrue(self.f.replies[0].closed)
        self.assertEqual(self.b.source, "local")
        self.assertTrue(self.b.deferred)
        self.f.step(1.5)
        self.assertEqual((self.b.message, self.b.source), ("我也摇摇小尾巴！", "cloud"))
        self.assertFalse(self.b.deferred)
        self.b.picture(screen)
        self.f.step(7.1)
        self.assertIsNotNone(self.b.picture(screen))
        self.assertFalse(self.b.message)
        self.assertIsNone(self.b.picture(screen))

    def test_leave_cancels_reply_and_delays_reopen(self):
        cam = self.start()
        self.f.step(7, "cup")
        self.b.leave()
        self.assertTrue(cam.closed and self.f.replies[0].closed)
        self.assertFalse(self.b.message)
        self.f.step(0.3)
        self.assertIsNone(self.b.sensor)
        self.f.step(1.6)
        self.assertEqual(len(self.f.cameras), 2)
        self.b.leave(background=True)
        self.f.cameras[1].sock.close.assert_called_once()
        self.b.leave()
        self.assertIsNone(self.b.closing)
        self.assertTrue(self.f.cameras[1].closed)

    def test_network_failure_and_stale_reply(self):
        self.start()
        self.f.step(0.2, "wave")
        self.f.replies[0].line = OSError()
        self.f.step(4)
        self.assertEqual(self.b.message, buddy.LOCAL["wave"])
        self.assertEqual(self.b.budget.remaining(), 119)
        self.f.step(50, "palm")
        self.f.replies[-1].line = "迟来的回话"
        self.f.step(0.1)
        self.f.step(0.25, "thumb")
        self.f.step(2)
        self.assertEqual((self.b.message, self.b.source), (buddy.LOCAL["thumb"], "local"))

    def test_temperature_memory_and_pause_marker(self):
        first = self.start()
        self.f.step(5, "apple")
        self.f.stats["celsius"] = 73
        self.f.step(3)
        self.assertEqual(self.b.status, "warm")
        self.assertTrue(first.closed and self.f.replies[0].closed)
        self.f.stats["celsius"] = 66
        self.f.step(6)
        self.assertIsNone(self.b.sensor)
        self.f.stats["celsius"] = 60
        self.f.step(6)
        self.assertEqual(self.b.status, "on")
        self.f.stats["available"] = 105
        self.f.step(4)
        self.assertEqual(self.b.status, "low")
        self.f.stats["available"] = 145
        self.f.step(6)
        self.assertIsNone(self.b.sensor)
        self.f.stats["available"] = 222
        marker = self.base / "buddy-pause"
        marker.touch()
        self.f.step(6)
        self.assertEqual(self.b.status, "busy")
        self.assertIsNone(self.b.sensor)
        marker.unlink()
        self.f.step(6)
        self.assertEqual(self.b.status, "on")

    def test_camera_error_backoff_and_retry(self):
        self.b.choose("cloud")
        start = Mock(side_effect=[FileExistsError(), OSError(), OSError(), FakeCamera()])
        self.b.make_camera = start
        self.f.step()
        self.assertEqual(self.b.status, "busy")
        self.f.step(1)
        self.assertEqual(start.call_count, 1)
        self.f.clock.advance(3)
        self.b.tick()
        self.assertEqual(self.b.status, "error")
        delay = self.b.retry - self.f.clock()
        self.f.step(delay + 0.1)
        self.assertGreater(self.b.retry - self.f.clock(), delay)
        self.f.step(self.b.retry - self.f.clock() + 0.1)
        self.assertEqual((self.b.status, self.b.failures), ("on", 0))
        cam = self.b.sensor
        self.f.step(0.3, OSError())
        self.assertTrue(cam.closed)
        self.assertEqual(self.b.status, "error")

    def test_configuration_save_error_stops_camera(self):
        initial = self.start("local")
        with patch.object(buddy, "save", side_effect=OSError("full")):
            self.b.choose("cloud")
        self.assertTrue(initial.closed)
        self.assertEqual(self.b.mode, "off")
        self.assertTrue(self.b.message)


class TransportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.clock = Clock()

    def test_sliding_120_and_restart(self):
        for i in range(120):
            budget = bio.Budget(self.base, self.clock)
            self.assertEqual(budget.remaining(), 120 - i)
            self.assertTrue(budget.reserve())
            self.clock.advance(5)
            self.assertFalse(budget.reserve())
            self.clock.advance(25 if i != 119 else 24)
        self.assertFalse(bio.Budget(self.base, self.clock).reserve())
        self.assertEqual(budget.remaining(), 0)
        self.clock.advance(1)
        self.assertEqual(budget.remaining(), 1)
        self.assertTrue(budget.reserve())
        self.assertFalse(bio.Budget(self.base, self.clock).reserve())
        self.clock.advance(30)
        self.assertEqual(bio.Budget(self.base, self.clock).remaining(), 1)

    def test_unknown_budget_time_or_disk_failure_blocks_dispatch(self):
        b = bio.Budget(self.base, self.clock)
        self.clock.now = 400
        self.assertFalse(b.reserve())
        self.clock.now = 1710000000.0
        with patch.object(bio, "save", side_effect=OSError("read-only")):
            self.assertFalse(b.reserve())
        self.assertEqual(b.remaining(), 120)
        for bad in (["invalid"], [True], [-1], [1234] * 7, [1710000000] * 121, [1710000000, "bad"]):
            bio.save(b.path, bad)
            self.assertFalse(bio.Budget(self.base, self.clock).reserve())
        b.path.write_text("{")
        self.assertFalse(bio.Budget(self.base, self.clock).reserve())

    def test_camera_lease_exclusive_and_replacement_safe(self):
        marker = self.base / "busy"
        first = bio.MediaLease(marker, self.base)
        other = self.base / "other"
        other.mkdir()
        next_owner = bio.MediaLease(marker, other)
        first.acquire()
        with self.assertRaises(FileExistsError):
            next_owner.acquire()
        first.release()
        self.assertFalse(marker.exists())
        first.acquire()
        marker.rename(self.base / "old")
        marker.write_text("723")
        first.release()
        self.assertEqual(marker.read_text(), "723")

    def test_camera_lease_fails_closed_on_write_error(self):
        marker = self.base / "busy"
        lease = bio.MediaLease(marker, self.base)
        with patch.object(bio, "save", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                lease.acquire()
        self.assertFalse(marker.exists())

    def test_sensor_transport_requires_handshake_and_heartbeat(self):
        c = bio.Camera.__new__(bio.Camera)
        c.proc = Mock()
        c.proc.poll.return_value = None
        c.sock = Mock()
        c.timeout = 9
        c.ready = False
        c.sock.recv.side_effect = [
            b"palm",
            b"ready",
            b"alive",
            b"palm",
            BlockingIOError(),
            BlockingIOError(),
        ]
        with self.assertRaises(OSError):
            c.poll(0.1)
        self.assertEqual(c.poll(2), "palm")
        self.assertTrue(c.ready)
        self.assertIsNone(c.poll(3))
        with self.assertRaises(OSError):
            c.poll(99)

    def test_panel_requests_fresh_preview_only_and_discards_stale_frames(self):
        c = bio.Camera.__new__(bio.Camera)
        c.proc = Mock()
        c.proc.poll.return_value = None
        c.sock = Mock()
        c.timeout = 9
        c.ready = True
        sample = b'a' * (192 * 144 * 3)
        self.assertTrue(c.set_preview(True))
        first = c.preview_token
        c.sock.recv.side_effect = [first + sample, b'Hpalm', b'palm']
        self.assertEqual(c.poll(0.2), 'palm')
        self.assertEqual((c.hand, c.hand_at), ('palm', 0.2))
        self.assertEqual(c.preview, sample)
        self.assertTrue(c.set_preview(False))
        self.assertIsNone(c.preview)
        self.assertTrue(c.set_preview(True))
        self.assertNotEqual(c.preview_token, first)
        c.sock.recv.side_effect = [first + sample, b'H', BlockingIOError()]
        self.assertIsNone(c.poll(0.3))
        self.assertEqual(c.hand, '')
        self.assertIsNone(c.preview)

    def test_reply_transport_timeout_and_nonprintables(self):
        r = bio.Reply.__new__(bio.Reply)
        r.proc = Mock()
        r.until = 10
        r.proc.poll.return_value = None
        self.assertIsNone(r.poll(9))
        self.assertEqual(r.poll(11), "")
        r.proc.poll.return_value = 0
        r.proc.stdout.read.return_value = b"bad\x00text"
        self.assertEqual(r.poll(4), "")
        r.proc.stdout.read.return_value = "春风来啦！".encode()
        self.assertEqual(r.poll(4), "春风来啦！")
        r.close()
        r.proc.stdout.close.assert_called_once()


def previews():
    """Use real Desktop.draw and Buddy.picture with synthetic icons and a fake response."""
    from desktop_ui import Desktop

    apps = [
        dict(id=k, name=v, icon="", managed=(i < 2))
        for i, (k, v) in enumerate(
            [
                ("minicpm_go", "MiniCPM Go"),
                ("benchmark", "跑分"),
                ("settings", "设置"),
                ("camera", "相机"),
                ("photos", "相册"),
                ("wifi", "网络"),
                ("video", "播放器"),
                ("app_store", "应用商店"),
                ("clock", "时钟"),
            ]
        )
    ]
    desktop = Desktop()
    desktop.clock = lambda: datetime(2026, 12, 19, 10, 27)
    out = ROOT / "docs"
    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(buddy, "STATE", Path(folder)),
        patch("desktop_ui._route", side_effect=lambda item: item["managed"]),
    ):
        base = desktop.draw(apps)
        f = Fixture(Path(folder))
        f.tap(411, 64)
        f.tap(322, 404)
        f.step()
        f.step(1, "fist")
        f.replies[0].line = "隔空碰个拳，今天也很有默契！"
        f.step(1.75)
        f.current.picture(base).save(out / "buddy-desktop.png")
        f.tap(411, 64)
        f.current.picture(base).save(out / "buddy-panel.png")
        f.current.leave()


if __name__ == "__main__":
    if sys.argv[1:] == ["--previews"]:
        previews()
    else:
        unittest.main()
