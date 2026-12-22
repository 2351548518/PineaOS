"""Synthetic GUI and frame timing tests. No hardware, network or saved profiles."""

import os, sys, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "tests/fixtures/legacy_ui"
sys.path.insert(0, str(APP))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import main
from panel import Panel
from pet import Pet


class IdleChat(unittest.TestCase):
    def setUp(self):
        self.data = {"session": {"id": "1", "name": "日常"}, "events": [], "jobs": [], "key": "yes"}
        self.api = Mock(return_value=self.data)
        self.panel = Panel(self.api)
        self.now = 1800000000
        self.panel.pet = Pet(clock=lambda: self.now)
        bg = patch("panel.background.remaining", return_value=0)
        self.remaining = bg.start()
        self.addCleanup(bg.stop)

    def test_steady_chat_reuses_pixels_and_actions(self):
        p = self.panel
        first = p.render()
        actions = p.actions
        with patch.object(p, "toolbar", wraps=p.toolbar) as draw:
            for i in range(8):
                self.now += 2
                self.assertIsNone(p.render(periodic=True))
            draw.assert_not_called()
        self.assertIs(first, p.im)
        self.assertIs(actions, p.actions)
        self.assertEqual(self.api.call_count, 9)
        self.assertEqual(p.tap(586, 42), "exit")

    def test_message_approval_and_session_updates_once(self):
        p = self.panel
        p.render()
        self.data["events"].append({"id": "7", "kind": "assistant", "text": "test"})
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual(self.api.call_count, 2)
        self.assertIsNone(p.render(periodic=True))
        self.data["jobs"].append({"id": "8", "state": "review", "kind": "app", "text": "demo"})
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual(self.api.call_count, 4)
        self.assertTrue(any(isinstance(key, tuple) and key[0] == "job" for _, key in p.actions))
        self.data["jobs"].clear()
        self.data["session"] = {"id": "2", "name": "工作"}
        p.input_text = "discard"
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual((p.sid, p.input_text), ("2", ""))

    def test_pet_expiry_visible_and_background_voice(self):
        p = self.panel
        p.render()
        self.now += 181
        self.assertIsNotNone(p.render(periodic=True))  # wake -> nap
        self.assertIsNone(p.render(periodic=True))
        p.pet.data["visible"] = False
        self.assertIsNotNone(p.render(periodic=True))
        self.remaining.return_value = 44
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual(p.background_seconds, 44)
        self.remaining.return_value = 0
        self.assertIsNotNone(p.render(periodic=True))
        self.assertIsNone(p.render(periodic=True))

    def test_same_data_after_service_failure_is_not_hidden(self):
        p = self.panel
        p.render()
        self.api.side_effect = OSError("offline")
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual(self.api.call_count, 2)
        self.assertIn("首页", [action for _, action in p.actions])
        self.api.side_effect = None
        self.assertIsNotNone(p.render(periodic=True))
        self.assertEqual(self.api.call_count, 3)

    def test_nonidle_and_overlay_always_redraw(self):
        p = self.panel
        p.render()
        p.overlay = "drawer"
        self.assertIsNotNone(p.render(periodic=True))
        p.overlay = ""
        p.live = SimpleNamespace(
            active=True, muted=False, casual=False, video=False, status="ok", draft=""
        )
        self.assertIsNotNone(p.render(periodic=True))
        self.assertIsNotNone(p.render(periodic=True))
        self.assertIsNotNone(p.render())

    def test_display_holds_physical_bytes_and_bypasses_maix_only_for_host(self):
        canvas = self.panel.render()
        physical = Mock()
        image = Mock()
        owner = main.present(physical, image, canvas)
        self.assertIs(owner[0], image.from_bytes.call_args.args[3])
        self.assertIs(owner[1], physical.show.call_args.args[0])

        class Hosted:
            pinea_rgb = True
            show_rgb = Mock()

        screen = Hosted()
        self.assertIsNone(main.present(screen, image, canvas))
        screen.show_rgb.assert_called_once_with(canvas.tobytes())
        image.from_bytes.assert_called_once()

    def test_short_edge_gestures_accelerate_only_while_hosted(self):
        for pt in ((320, 456), (210, 9), (21, 200), (618, 270)):
            self.assertEqual(main.touch_delay(main.edge_drag(pt, 0.25, True), False), 0.006)
            self.assertEqual(main.touch_delay(main.edge_drag(pt, 0.25, False), False), 0.035)
            self.assertEqual(main.touch_delay(main.edge_drag(pt, 1.3, True), False), 0.035)
        self.assertEqual(main.touch_delay(main.edge_drag((320, 455), 0.1, True), False), 0.035)
        self.assertEqual(main.touch_delay(main.edge_drag(None, 0.1, True), True), 0.013)

    def test_partial_edge_gesture_never_hits_a_control_or_a_drawer(self):
        class Hosted:
            def navigation(self, *args):
                return None

        panel = Mock(banner="")
        for touch in (Hosted(), object()):
            for contact in (
                (619, 47, -16, 0, 16),
                (620, 354, -9, 0, 28),
                (4, 187, 90, 102, 192),
                (271, 468, 0, -51, 51),
            ):
                self.assertIsNone(main.touch_action(panel, touch, *contact))
        self.assertEqual(panel.mock_calls, [])

    def test_direct_launch_back_pops_before_exiting(self):
        p = self.panel
        p.goto("后台中心", dict(back="功能"))
        self.assertIsNone(main.touch_action(p, object(), 6, 190, 107, 12, 119))
        self.assertEqual(p.page, "功能")
        self.assertIsNone(main.touch_action(p, object(), 618, 300, -103, 5, 108))
        self.assertEqual(p.page, "首页")
        self.assertEqual(main.touch_action(p, object(), 6, 190, 104, 6, 110), "home-os")
        self.assertEqual(main.touch_action(p, object(), 309, 466, 9, -72, 81), "home-os")

    def test_hosted_back_and_ordinary_chat_swipe_have_separate_owners(self):
        class Hosted:
            def navigation(self, *args):
                return "back"

        p = self.panel
        p.render()
        self.assertIsNone(main.touch_action(p, Hosted(), 372, 175, -90, 5, 95))
        self.assertEqual(p.overlay, "quick")
        self.assertIsNone(main.touch_action(p, Hosted(), 637, 280, -110, -11, 121))
        self.assertEqual(p.overlay, "")
        self.assertEqual(main.touch_action(p, Hosted(), 8, 205, 145, 1, 146), "home-os")

    def test_chat_timeline_deadline_inside_system_drag(self):
        samples = []

        class Touch:
            def read(self):
                samples.append(1)
                return ((0, 0, 0), (315, 468, 1), (315, 350, 1), (315, 350, 0))[len(samples) - 1]

            def read_idle(self):
                return self.read()

            def navigation(self, *args):
                return "home"

        class Screen:
            pinea_rgb = True
            show_rgb = Mock()

        screen = Screen()
        sdk = SimpleNamespace(
            app=SimpleNamespace(need_exit=lambda: len(samples) >= 4),
            image=Mock(),
            touchscreen=SimpleNamespace(TouchScreen=Touch),
        )

        def clock():
            return 100.0 if len(samples) <= 1 else 102.1 + len(samples) * 0.05

        self.panel.apps = {"benchmark": "demo"}
        with (
            patch.dict(sys.modules, {"maix": sdk}),
            patch.object(main, "Panel", return_value=self.panel),
            patch.object(main, "Pet", return_value=self.panel.pet),
            patch.object(main.time, "monotonic", side_effect=clock),
            patch.object(main.time, "sleep"),
        ):
            main.run(screen)
        self.assertEqual(len(samples), 4)
        self.assertEqual(self.api.call_count, 1)
        screen.show_rgb.assert_called_once()

    def test_bounded_wait_for_three_input_adapters(self):
        class Hosted:
            def read_idle(self):
                return (30, 20, 1)

            def read(self):
                return (1, 2, 3)

        self.assertEqual(main.read_touch(Hosted(), True), (30, 20, 1))
        self.assertEqual(main.read_touch(Hosted(), False), (1, 2, 3))
        hw = SimpleNamespace(available=Mock(return_value=True), read=Mock(return_value=(42, 84, 0)))
        self.assertEqual(main.read_touch(hw, True), (42, 84, 0))
        self.assertLessEqual(hw.available.call_args.args[0], 100)
        with patch.object(time, "sleep") as pause:
            self.assertEqual(main.read_touch(SimpleNamespace(read=hw.read), True), (42, 84, 0))
            pause.assert_called_once_with(0.035)

    def test_hosted_loop_waits_and_exits_without_more_pixels(self):
        # Initial poll, one periodic check with no changes, then touch and
        # release the in-app close button. No SDK module or device is opened.
        samples = []

        class Touch:
            def read(self):
                samples.append("poll")
                return (588, 42, 0)

            def read_idle(self):
                samples.append("wait")
                return (588, 42, int(len(samples) == 3))

        class Screen:
            pinea_rgb = True
            show_rgb = Mock()

        screen = Screen()
        sdk = SimpleNamespace(
            app=SimpleNamespace(need_exit=lambda: len(samples) > 4),
            image=Mock(),
            touchscreen=SimpleNamespace(TouchScreen=Touch),
        )

        def service(route):
            if route == "apps":
                return {"apps": [{"id": "benchmark", "name": "demo"}]}
            return self.api(route)

        def clock():
            return 100 if len(samples) <= 1 else 102 + len(samples) * 0.1

        with (
            patch.dict(sys.modules, {"maix": sdk}),
            patch.object(main, "call", service),
            patch.object(main, "Pet", return_value=self.panel.pet),
            patch.object(main.time, "monotonic", side_effect=clock),
            patch.object(main.time, "sleep"),
        ):
            main.run(screen)
        self.assertEqual(samples, ["poll", "wait", "wait", "poll"])
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(screen.show_rgb.call_count, 1)
        sdk.image.from_bytes.assert_not_called()


if __name__ == "__main__":
    unittest.main()
