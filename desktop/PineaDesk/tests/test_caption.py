"""O5 subtitles, tested with in-memory packets, a fake clock and a synthetic camera."""

import sys
import socket
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_video as video
import buddy_ui as ui
import buddy_io as bio


class Wire(unittest.TestCase):
    def voice(self, *data):
        v = bio.Voice.__new__(bio.Voice)
        v.video = Mock()
        v.video.recv.side_effect = [*data, BlockingIOError()]
        v.pose = ""
        v.caption_barrier = 0.0
        return v

    def test_latest_valid_snapshot_only(self):
        v = self.voice(
            "P前".encode(),
            "P中文 Text\n2\u202e".encode(),
            b"\xff",
            b"U\xff",
            b"P" + b"A" * 161,
            b"Xbutton",
            b"P" + b"Z" * 645,
        )
        self.assertEqual(v.take_caption(), ("pet", "中文 Text 2"))
        self.assertEqual(self.voice("U测试".encode()).take_caption(), ("user", "测试"))
        self.assertEqual(self.voice(b"Pold", b"C").take_caption(), ("pet", ""))
        self.assertIsNone(self.voice(b"PP" * 330, b"U", b"Cbad", b"").take_caption())
        line = "🐱" * 160
        self.assertEqual(self.voice(("P" + line).encode()).take_caption(), ("pet", line))

    def test_cut_suppresses_buffered_frames_until_clear(self):
        v = self.voice(b"Pdelayed", BlockingIOError(), b"C", b"Pnew")
        v.video.send.return_value = 1
        self.assertTrue(v.interrupt())
        self.assertIsNone(v.take_caption())
        self.assertEqual(v.take_caption(), ("pet", "new"))

    @unittest.skipUnless(
        hasattr(socket, "SOCK_SEQPACKET") and hasattr(socket, "AF_UNIX"), "Linux transport"
    )
    def test_duplex_with_real_kernel_packets(self):
        v = self.voice()
        left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with left, right:
            left.setblocking(False)
            right.settimeout(0.5)
            v.video = left
            v.submit(b"Jframe")
            right.send("P你".encode())
            right.send("P你好呀！".encode())
            self.assertEqual(v.take_caption(), ("pet", "你好呀！"))
            self.assertEqual(right.recv(8), b"Jframe")
            self.assertIsNone(v.take_caption())
            self.assertTrue(v.interrupt())
            self.assertEqual(right.recv(8), b"I")
            right.send(b"C")
            self.assertEqual(v.take_caption(), ("pet", ""))


class CaptionLifecycle(unittest.TestCase):
    def setUp(self):
        e = video.DesktopVideo()
        self.addCleanup(e.doCleanups)
        e.setUp()
        self.e = e
        self.b = e.b
        e.worker.take_caption.return_value = None
        e.worker.take_pose.return_value = ""
        e.start()
        e.cam.take_video.return_value = b"Jfresh"

    def tick(self, seconds, packet=None, status="listening"):
        e = self.e
        e.worker.poll.return_value = status
        e.worker.take_caption.return_value = packet
        e.f.step(seconds)
        return self.b.picture(e.screen, packed=True)

    def test_redraw_without_new_camera_or_animation(self):
        first = self.tick(0)
        next_frame = self.tick(0, ("pet", "一只小猫"))
        self.assertNotEqual(first, next_frame)
        self.assertIsNone(self.tick(0))
        self.assertNotIn("一只小猫", repr(self.b.last_frame))
        change = self.tick(0, ("pet", "一只小猫看到了红色杯子"))
        self.assertNotEqual(next_frame, change)
        self.assertEqual(first[: 259 * 1920], change[: 259 * 1920])
        self.assertEqual(first[360 * 1920 :], change[360 * 1920 :])
        self.assertEqual(self.tick(0, ("pet", "")), first)
        self.assertFalse(ui._caption_band.pixels)

    def test_linger_for_reading_and_release(self):
        self.tick(0.1, ("pet", "很好看呀"), "speaking")
        self.tick(9, None, "speaking")
        self.tick(7.99)
        self.assertEqual(self.b.caption.text, "很好看呀")
        self.tick(0.02)
        self.assertFalse(self.b.caption.text)
        self.assertFalse(ui._caption_band.pixels)
        self.tick(0.1, ("user", "蓝色"))
        self.assertEqual(self.b.caption.speaker, "user")
        self.tick(0.1, ("pet", "我看到了"))
        self.assertEqual(self.b.caption.speaker, "pet")
        self.assertEqual(self.b.caption.text, "我看到了")
        self.e.tap(420, 414)
        self.assertFalse(self.b.caption.text)
        self.tick(0.01, ("pet", "延迟旧消息"), "interrupted")
        self.assertFalse(self.b.caption.text)
        self.assertFalse(ui._caption_band.pixels)

    def test_exit_releases_text_and_raster_no_disk_history(self):
        text = "画面中的测试短句"
        self.tick(0.1, ("pet", text), "speaking")
        self.assertTrue(ui._caption_band.pixels)
        self.b.leave()
        self.assertFalse(self.b.caption.text)
        self.assertFalse(ui._caption_band.pixels)
        self.assertIsNone(self.b.last_frame)
        self.assertEqual(ui._call_surface.cache_info().currsize, 0)
        for f in self.e.base.rglob("*"):
            if f.is_file():
                self.assertNotIn(text.encode(), f.read_bytes())

    def test_timeout_clears_all(self):
        self.tick(299.8, ("pet", "再见啦"))
        self.e.f.step(0.3)
        self.assertEqual(self.b.sheet, "note")
        self.assertFalse(self.b.caption.text)
        self.assertFalse(ui._caption_band.pixels)
        self.e.worker.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
