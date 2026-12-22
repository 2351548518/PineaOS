"""Run the real input path against a synthetic display, speaker and pet."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sheet as runner


class MemorySpeaker:
    def __init__(self):
        self.value = 60
        self.changes = []

    def read(self):
        return self.value

    def write(self, value):
        self.changes.append(value)
        if self.value is not None:
            self.value = value
        return self.value


class Levels(unittest.TestCase):
    def setUp(self):
        # Reuse the virtual clock, Gate and contact model without rerunning
        # SheetCases' original tests or touching ALSA on Linux hosts.
        guard = patch.object(
            runner.shade.Speaker, "_open", side_effect=AssertionError("ALSA access")
        )
        guard.start()
        self.addCleanup(guard.stop)
        self.run_ui = runner.SheetModel()
        self.addCleanup(self.run_ui.doCleanups)
        self.run_ui.setUp()
        self.sheet = self.run_ui.sheet
        self.host = self.run_ui.host
        self.speaker = self.sheet.speaker = MemorySpeaker()
        self.feed = self.run_ui.feed
        self.lift = self.run_ui.lift

    def tap(self, x, y):
        self.feed(x, y)
        self.lift()
        self.run_ui.settle()
        self.assertTrue(self.sheet.notified)
        self.assertEqual(self.sheet.rows, 480)

    def test_volume_drag_crosses_brightness_and_clamps_before_lift(self):
        self.run_ui.expand()
        self.feed(370, 182)
        self.feed(386, 182)
        self.assertEqual(self.speaker.read(), 65)
        self.assertEqual(self.sheet.metrics.get("drag"), "volume")
        self.feed(448, 103)
        self.assertEqual(self.speaker.read(), 83)
        self.feed(630, 75)
        self.assertEqual(self.speaker.read(), 100)
        self.assertEqual(self.host.screen.changes, [])
        self.lift()  # Driver reports (0, 0), not the last valid coordinate.
        self.assertEqual(self.speaker.changes, [65, 83, 100])
        self.assertIsNone(self.sheet.drag_key)
        self.assertNotIn("drag", self.sheet.metrics)
        self.assertEqual(self.sheet.rows, 480)
        self.run_ui.collapse()
        self.run_ui.settle()
        self.run_ui.restored(self.host.buffer)

    def test_volume_drag_coalesces_writes_and_flushes_last_position(self):
        self.run_ui.expand()
        self.host.period = 0.12
        self.feed(251, 182)
        self.feed(303, 182)
        self.feed(350, 182)
        self.feed(386, 182)
        self.assertEqual(self.speaker.changes, [40])
        # Three 32 ms samples, including release, fit in one display period.
        self.lift()
        self.assertEqual(self.speaker.changes, [40, 65])
        self.assertEqual(self.sheet.metrics["volume"], 65)

    def test_swipe_up_on_volume_returns_to_latest_frame_without_writing(self):
        self.run_ui.expand()
        for point in ((386, 182), (390, 170), (388, 106), (380, 62)):
            self.feed(*point)
        latest = self.run_ui.publish(99)
        self.lift()
        self.run_ui.settle()
        self.run_ui.restored(latest)
        self.assertEqual(self.speaker.changes, [])
        self.assertEqual(self.host.screen.changes, [])

    def test_swipe_from_mute_does_not_toggle_or_claim_slider(self):
        self.run_ui.expand()
        for point in ((50, 183), (54, 161), (97, 142), (240, 100)):
            self.feed(*point)
        self.lift()
        self.run_ui.settle()
        self.run_ui.restored(self.host.buffer)
        self.assertEqual(self.speaker.changes, [])
        self.assertEqual(self.host.screen.changes, [])

    def test_vertical_intent_cannot_become_a_volume_drag(self):
        self.run_ui.expand()
        for point in ((296, 182), (298, 161), (302, 182), (432, 182)):
            self.feed(*point)
        self.lift()
        self.run_ui.settle()
        self.assertEqual(self.speaker.changes, [])
        self.tap(386, 182)  # Direction lock does not survive finger-up.
        self.assertEqual(self.speaker.changes, [65])

    def test_mute_returns_to_current_volume_even_after_an_external_change(self):
        self.run_ui.expand()
        self.speaker.value = 71
        self.tap(50, 183)
        self.assertEqual(self.sheet.metrics["volume"], 0)
        self.tap(50, 183)
        self.assertEqual(self.speaker.changes, [0, 71])
        self.assertEqual(self.sheet.metrics["volume"], 71)
        self.assertEqual(self.host.screen.changes, [])

    def test_drag_to_zero_remembers_level_before_drag_across_app_switch(self):
        self.run_ui.expand()
        self.tap(386, 184)
        for point in ((386, 184), (290, 184), (183, 184), (85, 184)):
            self.feed(*point)
        self.lift()
        self.assertEqual(self.speaker.changes, [65, 36, 4, 0])
        self.assertEqual(self.sheet.metrics["volume"], 0)
        self.run_ui.collapse()
        self.run_ui.settle()
        self.sheet.bind(dict(id="settings", name="设置"), kind="system")
        self.sheet.open()
        self.run_ui.settle()
        self.tap(50, 183)
        self.assertEqual(self.speaker.read(), 65)
        self.assertEqual(self.sheet.metrics["volume"], 65)

    def test_speaker_missing_does_not_block_light_or_recovery(self):
        self.speaker.value = None
        self.run_ui.expand()
        self.assertIsNone(self.sheet.metrics["volume"])
        self.tap(50, 183)
        self.tap(386, 184)
        self.feed(200, 182)
        self.feed(490, 182)
        self.lift()
        self.run_ui.settle()
        self.assertEqual(self.speaker.changes, [])
        self.tap(448, 107)
        self.assertEqual(self.host.screen.changes, [85.0])
        self.speaker.value = 48
        self.run_ui.now += 3.1
        self.sheet.tick()
        self.assertEqual(self.sheet.metrics["volume"], 48)
        self.tap(50, 183)
        self.tap(50, 183)
        self.assertEqual(self.speaker.changes, [0, 48])

    def test_failed_backlight_probe_leaves_volume_usable(self):
        self.host.screen.get_backlight = Mock(side_effect=OSError("no PWM"))
        self.run_ui.expand()
        self.assertIsNone(self.sheet.metrics["brightness"])
        self.tap(448, 107)
        self.tap(251, 185)
        self.assertEqual(self.host.screen.changes, [])
        self.assertEqual(self.speaker.changes, [24])

    def test_loss_of_speaker_during_drag_releases_ownership(self):
        self.run_ui.expand()
        self.feed(200, 182)
        self.feed(300, 182)
        self.speaker.value = None
        self.feed(448, 182)
        self.lift()
        self.assertIsNone(self.sheet.drag_key)
        self.assertIsNone(self.sheet.metrics["volume"])
        self.assertNotIn("drag", self.sheet.metrics)
        self.tap(448, 107)
        self.assertEqual(self.host.screen.changes, [85.0])

    def test_pwm_write_error_cannot_leave_the_brightness_thumb_active(self):
        self.run_ui.expand()
        self.feed(200, 103)
        self.feed(300, 103)
        self.host.screen.set_backlight = Mock(side_effect=OSError("lost PWM"))
        self.feed(448, 103)
        self.lift()
        self.assertIsNone(self.sheet.drag_key)
        self.assertFalse(self.sheet.drag_light)
        self.assertIsNone(self.sheet.metrics["brightness"])
        self.assertNotIn("drag", self.sheet.metrics)
        self.tap(386, 182)
        self.assertEqual(self.speaker.changes, [65])

    def desktop(self, pet=None):
        self.sheet.bind()
        h = self.host
        h.app = SimpleNamespace(need_exit=lambda: False)
        h.ending = h.error = h.wait_lift = False
        h.current = h.confirm = h.pressed = h.drag = None
        h.activity_tick = Mock()
        h.wait_desktop = Mock()
        h.home_status = Mock()
        h.home_image = object()
        h.camera_busy = Mock(return_value=False)
        h.buddy = SimpleNamespace(
            opened=pet is not None,
            sheet=pet or "",
            contact=None,
            leave=Mock(),
            tick=Mock(),
            last_frame=b"previous",
            intercept=Mock(side_effect=AssertionError("Leaked to pet")),
            sensor=None,
            lens_request=False,
            picture=Mock(),
        )
        self.pet_frame = bytes((41, 23, 107)) * (640 * 480)
        h.buddy.picture.return_value = self.pet_frame
        if pet is None:
            h.home = Mock()

    def sample(self, x=0, y=0, down=False):
        self.run_ui.now += 0.032
        self.host.touch = SimpleNamespace(read=lambda: (x, y, down))
        self.assertIs(self.host.sample27(), False)

    def stroke(self, *points):
        for point in points:
            self.sample(*point, True)
        self.sample()
        for _ in range(10):
            if self.sheet.target is None:
                return
            self.sample()
        self.fail("Desktop transition did not settle")

    def test_desktop_supports_both_levels(self):
        self.desktop()
        self.stroke((320, 8), (320, 187))
        self.assertFalse(self.sheet.pet_view)
        self.assertEqual(self.sheet.hit(242, 428), "@recent")
        self.stroke((250, 103), (448, 103))
        self.stroke((251, 182), (386, 182))
        self.assertEqual(self.host.screen.get_backlight(), 85.0)
        self.assertEqual(self.speaker.read(), 65)
        self.stroke((306, 469), (306, 298))
        self.host.home.assert_called_once()

    def test_pet_call_keeps_ticking_and_resumes_without_dismissal(self):
        self.desktop("live")
        self.stroke((330, 8), (332, 182))
        pet = self.host.buddy
        self.assertTrue(self.sheet.pet_view)
        self.assertEqual(self.sheet.panel_plan[0][0], "宠物实时聊")
        self.assertIsNone(self.sheet.hit(242, 428))
        ticks = pet.tick.call_count
        self.sample()
        self.assertGreater(pet.tick.call_count, ticks)
        self.stroke((50, 183))
        self.assertEqual(self.speaker.read(), 0)
        self.stroke((448, 107))
        self.assertEqual(self.host.screen.get_backlight(), 85.0)
        pet.picture.assert_not_called()
        self.stroke((306, 469), (306, 298))
        self.assertFalse(self.sheet.busy)
        self.assertTrue(pet.opened)
        self.assertEqual(pet.sheet, "live")
        pet.leave.assert_not_called()
        self.host.home.assert_not_called()
        self.host.home_status.assert_called_once()
        self.assertIs(self.host.screen.last, self.pet_frame)

    def test_partial_pull_over_pet_restores_preview_without_home(self):
        self.desktop("")
        self.stroke((312, 8), (314, 38))
        self.assertFalse(self.sheet.busy)
        self.assertEqual(self.run_ui.events, [])
        self.host.buddy.leave.assert_not_called()
        self.host.home.assert_not_called()
        self.host.home_status.assert_not_called()
        self.assertIs(self.host.screen.last, self.pet_frame)


if __name__ == "__main__":
    unittest.main()
