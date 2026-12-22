"""Simulated video and audio channels only. No credentials, recording or MAP calls."""

import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
from test_buddy import Fixture
import buddy
import buddy_io as transport


class DesktopVideo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        marker = patch.object(buddy, "STATE", self.base)
        marker.start()
        self.addCleanup(marker.stop)
        self.f = Fixture(self.base)
        self.tap = self.f.tap
        self.b = self.f.current
        self.addCleanup(self.b.leave)
        self.worker = Mock()
        self.worker.poll.return_value = "listening"
        self.b.make_voice = Mock(return_value=self.worker)
        self.b.choose("cloud")
        self.f.step()
        self.cam = self.b.sensor
        self.cam.set_video = Mock(return_value=True)
        self.cam.set_preview = Mock(return_value=True)
        self.cam.video_at = self.f.clock()
        self.cam.take_video = Mock(return_value=None)
        self.cam.preview_id = 1
        self.cam.preview = bytes([11, 44, 66]) * (192 * 144)
        self.tap(406, 65)
        self.f.step(0.1)
        self.screen = Image.new("RGB", (640, 480))
        self.b.picture(self.screen)
        self.tap(540, 320)
        self.assertEqual(self.b.sheet, "talk")

    def start(self):
        self.tap(425, 416)
        self.assertEqual(self.b.sheet, "live")
        self.f.step(0.05)
        self.b.make_voice.assert_not_called()
        self.cam.video_at = self.f.clock()
        self.cam.take_video.return_value = b"Jfresh"
        self.f.step(0.05)
        self.b.make_voice.assert_called_once()
        self.worker.submit.assert_called_once_with(b"Jfresh")
        self.cam.take_video.return_value = None

    def test_preview_cancel_and_cancel_before_start(self):
        self.f.step(0.5, "wave")
        self.b.picture(self.screen, packed=True)
        self.assertTrue(self.b.previewing)
        self.cam.set_video.assert_not_called()
        self.tap(425, 416)
        self.tap(100, 413)
        self.assertEqual([c.args[0] for c in self.cam.set_video.call_args_list], [True, False])
        self.b.make_voice.assert_not_called()
        self.assertFalse(self.f.replies)
        self.assertEqual(self.b.budget.remaining(), 120)

    def test_expired_frame_cannot_start(self):
        self.f.step(1.6)
        self.tap(425, 416)
        self.assertEqual(self.b.sheet, "note")
        self.cam.set_video.assert_not_called()
        self.b.make_voice.assert_not_called()

    def test_camera_timeout_after_confirm(self):
        self.tap(425, 416)
        self.f.step(3.7)
        self.assertEqual(self.b.sheet, "note")
        self.b.make_voice.assert_not_called()
        self.assertEqual(self.b.budget.remaining(), 120)

    def test_no_automatic_replies_during_call_and_interrupt_keeps_input(self):
        self.start()
        self.worker.poll.return_value = "speaking"
        self.f.step(0.1, "wave")
        self.assertFalse(self.f.replies)
        self.tap(420, 414)
        self.worker.interrupt.assert_called_once()
        self.assertEqual(self.b.audio_status, "interrupted")
        self.cam.take_video.return_value = b"Jother"
        self.f.step(0.2)
        self.assertEqual(self.worker.submit.call_count, 2)
        self.tap(100, 413)
        self.worker.close.assert_called_once()
        self.assertIs(self.b.sensor, self.cam)
        self.assertEqual(self.b.budget.remaining(), 119)
        self.assertFalse(self.b.sheet)

    def test_stale_during_call_closes_audio(self):
        self.start()
        self.f.step(2.1)
        self.worker.close.assert_called_once()
        self.assertEqual(self.b.sheet, "note")
        self.assertFalse(self.b.audio)

    def test_call_timeout(self):
        self.start()
        self.cam.take_video.return_value = b"Jfresh"
        for delta in (60.1, 34.9, 120.0, 84.9):
            self.f.step(delta)
            self.worker.close.assert_not_called()
            self.assertEqual(self.b.sheet, "live")
        self.f.step(0.2)
        self.worker.close.assert_called_once()
        self.assertEqual(self.b.sheet, "note")
        self.assertEqual(self.b.notice, "实时对话已结束")
        self.assertEqual(self.b.live_until, 0)

    def test_capture_error(self):
        self.start()
        self.f.step(0.1, OSError("lost"))
        self.worker.close.assert_called_once()
        self.assertTrue(self.cam.closed)
        self.assertIsNone(self.b.sensor)

    def test_change_to_other_app(self):
        self.start()
        self.b.leave()
        self.worker.close.assert_called_once()
        self.assertTrue(self.cam.closed)
        self.assertFalse(self.b.opened)

    def test_lost_mode_or_maintenance(self):
        self.start()
        (self.base / "buddy-pause").touch()
        self.f.step(0.3)
        self.worker.close.assert_called_once()
        self.assertFalse(self.b.sheet)
        self.assertTrue(self.cam.closed)

    def test_live_updates_not_cached(self):
        self.start()
        raw = self.b.picture(self.screen, packed=True)
        self.assertIsInstance(raw, bytes)
        self.assertEqual(len(raw), 640 * 480 * 3)
        self.assertIsNone(self.b.picture(self.screen, packed=True))
        self.cam.preview_id += 1
        self.cam.preview = bytes(192 * 144 * 3)
        other = self.b.picture(self.screen, packed=True)
        self.assertNotEqual(raw, other)
        self.assertNotIn(self.cam.preview, self.b.last_frame)


class Channels(unittest.TestCase):
    def test_packets_never_cross_calls(self):
        c = transport.Camera.__new__(transport.Camera)
        c.sock = Mock()
        c.proc = Mock()
        c.proc.poll.return_value = None
        c.ready = True
        c.timeout = 100
        c.preview_token = b"P1"

        def frame(token, stamp):
            return token + struct.pack("!d", stamp) + b"\xff\xd8image\xff\xd9"

        self.assertTrue(c.set_video(True, 20.0))
        token = c.video_token
        valid = frame(token, 20.01)
        c.sock.recv.side_effect = [valid, BlockingIOError()]
        c.poll(20.03)
        self.assertEqual(c.take_video(), b"J" + valid[2:])
        self.assertIsNone(c.take_video())
        self.assertTrue(c.set_video(False, 20.04))
        self.assertTrue(c.set_video(True, 21.0))
        c.sock.recv.side_effect = [
            frame(token, 21.1),
            frame(c.video_token, 20.7),
            frame(c.video_token, 95.0),
            frame(c.video_token, float("nan")),
            frame(c.video_token, 21.1)[:-1],
            BlockingIOError(),
        ]
        c.poll(21.2)
        self.assertIsNone(c.take_video())
        c.sock.recv.side_effect = [
            frame(c.video_token, 21.4),
            frame(c.video_token, 21.3),
            BlockingIOError(),
        ]
        c.poll(21.5)
        self.assertEqual(c.take_video()[1:], frame(c.video_token, 21.4)[2:])

    @unittest.skipUnless(
        hasattr(socket, "SOCK_SEQPACKET") and hasattr(socket, "AF_UNIX"), "Linux transport"
    )
    def test_voice_reuses_lease_and_releases_socket(self):
        sockets = []

        def spawn(program, request, channel):
            sockets.append(channel.dup())
            return Mock()

        with (
            patch.object(transport, "_helper", side_effect=spawn),
            patch.object(transport.os, "set_blocking"),
            patch.object(transport, "MediaLease", side_effect=AssertionError("second lease")),
        ):
            v = transport.Voice("talk", 4, "", 1.0)
            with sockets[0] as remote:
                remote.settimeout(1)
                v.submit(b"Jframe")
                self.assertEqual(remote.recv(20), b"Jframe")
                self.assertTrue(v.interrupt())
                self.assertEqual(remote.recv(20), b"I")
                v.close()
                self.assertEqual(remote.recv(20), b"")
