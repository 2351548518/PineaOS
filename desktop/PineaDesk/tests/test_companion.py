"""End-to-end interaction tests with in-memory input and no device access."""

import base64
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
from test_buddy import Fixture
import buddy
import buddy_io as transport
import buddy_ui as ui


class CompanionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        folder_patch = patch.object(buddy, "STATE", self.base)
        folder_patch.start()
        self.addCleanup(folder_patch.stop)
        self.f = Fixture(self.base)
        self.b = self.f.current
        self.addCleanup(self.b.leave)
        self.b.make_voice = Mock()
        self.screen = Image.new("RGB", (640, 480))
        self.tap = self.f.tap

    def cloud(self):
        self.b.choose("cloud")
        self.f.step()
        sensor = self.b.sensor
        sensor.set_preview = Mock()
        sensor.preview_id = 1
        sensor.preview = bytes([20, 81, 200]) * (192 * 144)
        self.tap(406, 65)
        self.f.step(0.12)
        self.b.picture(self.screen)
        return sensor

    def test_manual_once_only_frozen_scene_and_model_pose(self):
        cam = self.cloud()
        self.tap(245, 320)
        self.assertEqual(self.b.sheet, "scene")
        self.f.step(0.4, "wave")
        self.assertFalse(self.f.replies)
        self.assertFalse(self.b.previewing)
        cam.preview = bytes(len(cam.preview))
        pic = self.b.picture(self.screen)
        self.assertEqual(pic.getpixel((110, 150)), (20, 81, 200))
        self.tap(430, 411)
        self.tap(430, 411)
        self.assertEqual(len(self.f.replies), 1)
        task = self.f.replies[0]
        self.assertEqual(set(task.packet), {"skin", "event", "image"})
        self.assertEqual(task.event, "scene")
        frame = Image.open(io.BytesIO(base64.b64decode(task.packet["image"])))
        self.assertEqual(frame.size, (192, 144))
        self.assertGreater(frame.getpixel((101, 40))[2], 190)
        self.assertIsNone(self.b.frozen)
        task.line = "请你来喝苹果茶！"
        task.pose = "heart"
        self.f.step(0.3)
        self.assertEqual(
            (self.b.message, self.b.pose, self.b.source), (task.line, "heart", "cloud")
        )
        self.assertFalse(self.b.opened)
        self.assertEqual(self.b.budget.remaining(), 119)
        self.assertFalse(any(p.suffix in (".jpg", ".png", ".raw") for p in self.base.iterdir()))

    def test_no_stale_frame_and_no_audio_without_consent(self):
        self.cloud()
        self.tap(245, 320)
        self.f.step(16)
        self.tap(430, 420)
        self.assertIsNone(self.b.frozen)
        self.tap(105, 420)
        for x in (394, 533):
            self.tap(x, 326)
            self.f.step(1)
            self.tap(115, 416)
        self.b.make_voice.assert_not_called()
        self.assertFalse(self.f.replies)
        self.assertEqual(self.b.budget.remaining(), 120)

    def test_offline_controls_never_start_media(self):
        self.tap(406, 65)
        for x in (245, 394, 533):
            self.tap(x, 326)
            self.tap(435, 410)
            self.assertEqual(self.b.sheet, "note")
            self.tap(105, 418)
            self.f.step(0.5)
        self.assertFalse(self.f.cameras or self.f.replies)
        self.b.make_voice.assert_not_called()

    def test_o5_shares_camera_and_stops_on_navigation(self):
        cam = self.cloud()
        cam.set_video = Mock(return_value=True)
        cam.video_at = self.f.clock()
        cam.take_video = Mock(return_value=b"Jsynthetic")
        self.b.make_voice.return_value.poll.return_value = "listening"
        self.tap(540, 320)
        self.tap(434, 410)
        self.f.step(0.2)
        self.assertFalse(cam.closed)
        self.assertIs(self.b.sensor, cam)
        self.b.make_voice.return_value.submit.assert_called_once_with(b"Jsynthetic")
        self.assertEqual(self.b.make_voice.call_args.args[:3], ("talk", 0, ""))
        self.assertEqual(self.b.audio_status, "listening")
        self.b.opened = False
        self.f.step(0.1)
        self.b.make_voice.return_value.close.assert_called_once()
        self.assertEqual([c.args[0] for c in cam.set_video.call_args_list], [True, False])
        self.assertIsNotNone(self.b.sensor)
        self.assertFalse(self.b.sheet)

    def test_reading_visible_line_only(self):
        self.cloud()
        self.b.last_line = "来和我比个耶吧！"
        self.tap(385, 319)
        self.assertEqual(self.b.spoken, self.b.last_line)
        self.tap(430, 420)
        if self.b.closing:
            self.b.closing.join()
        self.b.make_voice.return_value.poll.return_value = "speaking"
        self.f.step(0.2)
        self.assertEqual(self.b.make_voice.call_args.args[:3], ("say", 0, self.b.last_line))
        self.tap(111, 416)
        self.b.make_voice.return_value.close.assert_called_once()
        self.assertFalse(self.b.audio)

    def test_opt_in_summary_and_pet_isolation(self):
        self.cloud()
        self.tap(433, 47)
        self.tap(573, 50)
        self.f.step(1, "wave")
        self.assertEqual(self.f.replies[0].packet, dict(event="wave", skin=4))
        self.tap(408, 61)
        self.tap(84, 323)
        self.tap(405, 305)
        self.assertTrue(self.b.share)
        self.tap(112, 420)
        self.tap(572, 54)
        self.f.step(31, "palm")
        request = self.f.replies[-1].packet
        self.assertEqual(request, dict(event="palm", skin=4, memory=self.b.mind.context()))
        self.assertEqual(set(request["memory"]), {"mood", "period", "favorite", "bond"})
        self.tap(408, 61)
        self.tap(84, 323)
        self.tap(405, 305)
        self.assertFalse(self.b.share)
        self.tap(410, 421)
        self.tap(410, 421)
        self.assertEqual(self.b.sheet, "forget")
        self.f.step(0.8)
        self.tap(410, 421)
        self.assertEqual(self.b.mind.summary()["count"], 0)

    def test_simultaneous_manual_and_automatic_quota(self):
        q = self.b.budget
        for i in range(120):
            self.assertTrue(q.reserve(manual=True))
        for manual in (False, True):
            self.assertFalse(q.reserve(manual))
        self.assertEqual(transport.Budget(self.base, self.f.clock).remaining(), 0)
        self.f.clock.advance(3600)
        self.assertEqual(q.remaining(), 120)

    def test_inexact_consent_does_not_opt_in(self):
        for record in ({"summary": 1}, {"summary": True, "extra": 0}, [], None):
            transport.save(self.b.share_file, record)
            self.assertFalse(self.f.create().share)

    def test_generated_statuses_and_touch_controls(self):
        stats = self.b.mind.summary()
        for page in ui._DETAILS:
            pic = ui.detail(4, page, "测试提示", "speaking", stats, False, "来和我击个掌吧！", None)
            self.assertEqual(pic.size, (640, 480))
            self.assertEqual(ui.sheet_hit(93, 423, page), "back")
            self.assertIsNone(ui.sheet_hit(222, 422, page))
        self.assertEqual(
            [ui.hit(x, 324, True) for x in (94, 250, 390, 540)], ["memory", "scene", "say", "talk"]
        )
