"""Simulated O5 progress. No hardware access or cloud calls."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import test_video as video
import buddy_io, buddy_ui, buddy


class ReplyMotion(unittest.TestCase):
    def test_split_lines_keep_status_and_one_shot_cue(self):
        v = buddy_io.Voice.__new__(buddy_io.Voice)
        v.proc = Mock()
        v.proc.poll.return_value = None
        v.video = object()
        v.until, v.tail, v.status, v.pose = 350, b"", "connecting", ""
        chunks = [
            b"pose:hu",
            b"g\nspeaking\nlistening\n",
            b"pose:unknown\n",
            b"pose:wave\ninterrupted\n",
            b"session_timeout\n",
        ]
        with patch.object(buddy_io.os, "read", side_effect=chunks):
            for sec, state, pose in (
                (100, "connecting", ""),
                (101, "listening", "hug"),
                (250, "listening", ""),
                (290, "interrupted", ""),
            ):
                self.assertEqual(v.poll(sec), state)
                self.assertEqual(v.take_pose(), pose)
                self.assertEqual(v.take_pose(), "")
            v.proc.poll.return_value = 2
            self.assertEqual(v.poll(291), "session_timeout")

    def test_temporarily_preserve_reply_pose(self):
        m = buddy.CallMotion()
        m.reset(10)
        self.assertEqual(m.sample(10)[0], "wave")
        m.update("connecting", None, 11)
        self.assertEqual(m.sample(11)[0], "tilt")
        m.update("speaking", "hug", 12)
        m.update("listening", "", 12.1)
        self.assertEqual(m.sample(12.3), ("hug", 2))
        self.assertEqual(m.sample(13.3)[0], "idle")
        m.update("speaking", "untrusted", 14)
        self.assertEqual(m.sample(14)[0], "talk")
        m.update("interrupted", "heart", 15)
        self.assertEqual(m.sample(15)[0], "surprise")
        m.reset(15.2)
        self.assertEqual(m.sample(15.2)[0], "wave")

    def call(self):
        e = video.DesktopVideo()
        self.addCleanup(e.doCleanups)
        e.setUp()
        e.worker.take_pose.return_value = ""
        e.start()
        e.cam.take_video.return_value = b"Jfresh"
        return e

    def test_live_progress_even_without_new_preview(self):
        e = self.call()
        with patch.object(buddy_ui, "detail", wraps=buddy_ui.detail) as draw:

            def sample(dt):
                e.f.step(dt)
                self.assertIsNotNone(e.b.picture(e.screen, packed=True))
                return draw.call_args.kwargs

            self.assertEqual(sample(0)["remaining"], 300)
            e.worker.poll.return_value = "speaking"
            e.worker.take_pose.return_value = "heart"
            data = sample(60.0)
            self.assertEqual((data["pose"], data["frame"], data["remaining"]), ("heart", 0, 240))
            e.worker.take_pose.return_value = ""
            self.assertEqual(sample(0.3)["frame"], 2)
            self.assertEqual(sample(0.9)["pose"], "talk")
            self.assertEqual(sample(238.0)["remaining"], 1)
            e.tap(420, 414)
            self.assertEqual(e.b.call_motion.sample(e.f.clock())[0], "surprise")

    def test_service_timeout_is_reported_before_writing(self):
        e = self.call()
        e.worker.poll.return_value = "session_timeout"
        e.f.step(0.12)
        self.assertEqual(e.worker.submit.call_count, 1)
        self.assertEqual(e.b.notice, "云端会话已超时，可重新开始")
        e.worker.close.assert_called_once()
        self.assertEqual(e.b.live_until, 0)

    def test_idle_clock_and_held_edge_do_not_interrupt_call(self):
        from main import Host

        host = Mock(overlay=None, drag=None, pressed=False, pull=True)
        host.buddy.opened = True
        host.buddy.sheet = "live"
        host.companion_allowed.return_value = True
        Host.idle27(host)
        host.home.assert_not_called()
        Host.companion_tick(host)
        host.buddy.tick.assert_called_once()
        host.scanout.assert_not_called()


if __name__ == "__main__":
    unittest.main()
