"""Local synthetic safety and observation checks. No client, peripheral or API calls."""

import hashlib
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import lens
import main
import overlay
import routine
import session


def selector(title=0, active=0, counter=0):
    im = Image.new("RGB", (640, 480), (16, 44, 55))
    d = ImageDraw.Draw(im)
    dark = "#2a5263"
    mint = "#aef4db"
    card = "#204557"
    d.ellipse((17, 18, 75, 76), fill=card)
    d.line([(51, 37), (41, 47), (51, 57)], fill="white", width=3)
    d.rounded_rectangle((448, 19, 621, 75), 22, fill=dark)
    d.rectangle((504, 42, 557, 49), fill="white")
    for i in range(5):
        x = 20 + i * 122
        d.rounded_rectangle((x, 98, x + 111, 152), 22, fill=mint if i == active else dark)
        d.rectangle((x + 40, 120, x + 60, 131), fill=dark if i == active else "white")
    d.rounded_rectangle((20, 173, 619, 377), 22, fill=card)
    d.rectangle((48, 205, 133 + title * 18, 223), fill="white")
    d.rounded_rectangle((20, 400, 219, 459), 22, fill=dark)
    d.rectangle((86, 423, 156, 438), fill="white")
    d.rounded_rectangle((420, 400, 619, 459), 22, fill=mint)
    d.rectangle((485, 423, 556, 438), fill="#12343b")
    d.rectangle((299, 424, 307 + counter * 6, 438), fill="#b6d1db")
    return im


def menu(index=0, marker=None, held=False):
    mark = index if marker is None else marker
    return b"R", selector(index, mark, mark).tobytes()


class BenchmarkInputs(unittest.TestCase):
    def test_desktop_and_agent_match_reviewed_release(self):
        root = Path(__file__).resolve().parents[3]
        source = root / "agent/MiniCPM_Go/app/automation/screen/observe.py"
        if not source.is_file():
            self.skipTest("standalone desktop checkout")
        agent = runpy.run_path(str(source))
        self.assertEqual(routine._PAGES[0], agent["benchmark_page_pins"]()[0])
        self.assertEqual(routine._ENTRY, agent["BENCHMARK"])
        self.assertEqual(routine._ADAPTER, agent["BENCH_ADAPTER"])
        base = root / "apps/benchmark"
        for name, pin in (("main.py", routine._ENTRY), ("benchmark_adapter.py", routine._ADAPTER)):
            self.assertEqual(hashlib.sha256((base / "app" / name).read_bytes()).hexdigest(), pin)
        binary = base / "build/libapp.so"
        if binary.is_file():
            self.assertIn(hashlib.sha256(binary.read_bytes()).hexdigest(), routine._PAGES)


class RoutineTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.initial = menu()
        self.lens = lens.Lens()
        self.lens.request = Mock(side_effect=AssertionError("no network"))
        trust = patch.object(routine, "trusted_benchmark", return_value=True)
        self.trust = trust.start()
        self.addCleanup(trust.stop)
        self.lens.start("benchmark", *self.initial)
        self.click(400, 31)
        self.plan = self.lens.local
        self.plan.clock = lambda: self.now

    def tearDown(self):
        self.lens.request.assert_not_called()

    def click(self, x, y):
        self.assertEqual(self.lens.touch(x, y, 1), routine.ZERO)
        return self.lens.touch(x, y, 0)

    def tick(self, frame=None, advance=0.04):
        self.now += advance
        if frame:
            self.lens.present(*frame)
        self.lens.poll()
        return self.lens.touch(0, 0, 0)

    def arm(self):
        self.assertEqual(self.plan.phase, "confirm")
        self.assertEqual(self.click(484, 407), routine.ZERO)
        self.assertEqual(self.plan.phase, "arm")

    def select_mode(self):
        self.arm()
        self.assertEqual(self.tick(menu(), 0.51), (54, 452, 1))
        self.assertEqual(self.tick(menu(held=True), 0.14), (54, 452, 0))
        self.assertEqual(self.plan.phase, "observe")

    def test_benchmark_confirm_verify_back(self):
        self.assertEqual(self.tick(menu(), 1), routine.ZERO)
        self.select_mode()
        self.assertEqual(self.tick(menu()), routine.ZERO)
        changed = menu(1)
        self.assertEqual(self.tick(changed), routine.ZERO)
        self.assertEqual(self.tick(changed), routine.ZERO)
        self.assertEqual(
            self.plan.phase, "observe", "host redraw cannot count as a second observation"
        )
        self.assertEqual(self.tick(menu(1), 0.09), routine.ZERO)
        self.assertEqual(self.plan.phase, "checked")
        self.assertEqual(self.tick(menu(1), 0.58), (24, 24, 1))
        self.assertEqual(self.tick(menu(1), 0.14), (24, 24, 0))
        self.assertEqual(self.plan.phase, "exit")
        self.assertEqual(self.tick(menu(1)), routine.ZERO)

    def test_no_action_after_touch_or_stale_or_changed_menu(self):
        self.arm()
        self.assertEqual(self.tick(menu(1), 0.52), routine.ZERO)
        self.assertEqual(self.plan.phase, "halt")
        self.assertEqual(self.click(480, 420), routine.ZERO)
        self.assertFalse(self.lens.active)
        for raw in (self.initial, (b"R", bytes(640 * 480 * 3))):
            p = routine.Routine("benchmark", raw, clock=lambda: self.now)
            if raw is self.initial:
                p.touch(484, 407, 1, raw)
                p.touch(484, 407, 0, raw)
                p.observe(raw)
                self.now += 0.6
                self.assertEqual(p.touch(1, 1, 0, raw), routine.ZERO)
            self.assertEqual(p.phase, "halt")

    def test_manual_takeover_during_press(self):
        self.arm()
        self.assertEqual(self.tick(menu(), 0.55), (54, 452, 1))
        self.assertEqual(self.lens.touch(574, 420, 1), routine.ZERO)
        self.assertFalse(self.lens.active)

    def test_static_rust_page_uses_touch_heartbeat_and_requires_a_new_frame(self):
        self.arm()
        for _ in range(4):
            self.assertEqual(self.tick(None, 0.10), routine.ZERO)
        self.assertEqual(self.tick(None, 0.10), (54, 452, 1))
        self.assertEqual(self.tick(None, 0.13), (54, 452, 0))
        for _ in range(6):
            self.assertEqual(self.tick(None, 0.10), routine.ZERO)
        self.assertEqual(self.plan.phase, "observe")
        self.assertEqual(self.tick(menu(1), 0.02), routine.ZERO)
        self.assertEqual(self.tick(None, 0.11), routine.ZERO)
        self.assertEqual(self.plan.phase, "checked")
        self.assertEqual(self.tick(None, 0.30), routine.ZERO)
        self.assertEqual(self.tick(None, 0.28), (24, 24, 1))
        self.assertEqual(self.tick(None, 0.12), (24, 24, 0))

    def test_no_stale_four_tab_or_wrong_page(self):
        self.assertIsNone(routine.menu_signature((b"Q", bytes(640 * 480 * 4))))
        for bad in [(51, 414), (455, 414), (470, 35), (37, 246), (43, 110)]:
            im = selector()
            im.putpixel(bad, (0, 0, 0))
            self.assertIsNone(routine.menu_signature((b"R", im.tobytes())))
        self.select_mode()
        self.assertEqual(self.tick(menu(2)), routine.ZERO)
        self.assertEqual(self.plan.phase, "halt")

    def test_incomplete_change_does_not_dispatch_back(self):
        self.select_mode()
        self.assertEqual(self.tick(menu(1, marker=0)), routine.ZERO)
        self.assertEqual(self.plan.phase, "halt")
        self.assertEqual(self.tick(menu(1), 1), routine.ZERO)

    def test_no_replay_while_stuck(self):
        self.select_mode()
        for _ in range(12):
            self.assertEqual(self.tick(menu(), 0.40), routine.ZERO)
        self.assertEqual(self.plan.phase, "halt")

    def test_version_and_scope_rechecked_on_consent(self):
        self.trust.return_value = False
        self.assertEqual(self.click(484, 418), routine.ZERO)
        self.assertEqual(self.plan.phase, "halt")
        for app in ("settings", "minicpm_go", "@stock", *session.EXPERIMENTAL):
            self.assertEqual(routine.Routine(app, self.initial).phase, "halt")

    def test_desktop_walk_checks_each_page_and_highlights_only(self):
        state = [0]
        apps = tuple((str(i), "应用 " + str(i)) for i in range(19))
        trace = []

        def desktop(delta):
            state[0] += delta
            if delta:
                trace.append(delta)
            first = state[0] * 8
            hits = tuple(((20, 121, 157, 246), str(i)) for i in range(first, first + 8))
            return state[0], apps, hits

        self.lens.desktop = desktop
        self.lens.start("pineadesk", *self.initial)
        self.click(400, 31)
        plan = self.lens.local
        plan.clock = lambda: self.now
        self.assertEqual(plan.phase, "pick")
        self.click(540, 427)
        self.click(540, 427)
        self.click(75, 108)
        self.assertEqual(trace, [])
        self.assertEqual(self.lens.draw().size, (640, 480))
        self.click(480, 420)
        for _ in range(4):
            self.assertEqual(self.tick(advance=0.55), routine.ZERO)
        self.assertEqual(trace, [1, 1])
        self.assertEqual(plan.phase, "found")
        self.assertEqual(self.lens.draw().size, (640, 480))

    def test_desktop_rejects_unknown_or_busy_navigation(self):
        host = main.Host.__new__(main.Host)
        host.current = host.ending = host.error = host.confirm = host.drag = host.pressed = False
        host.page = 0
        host.overlay = Mock(target="pineadesk", active=True)
        host.home = Mock()
        host.ui = Mock(pages=3, settings=False, _hits=[])
        host.apps = [{"id": "sample", "name": "sample"}]
        self.assertIsNone(host.overlay_page(2))
        self.assertIsNone(host.overlay_page(-1))
        host.current = object()
        self.assertIsNone(host.overlay_page(1))
        host.home.assert_not_called()
        host.current = None
        self.assertEqual(host.overlay_page(1)[0], 1)
        host.home.assert_called_once_with()

    def test_host_walks_real_ui_and_never_launches(self):
        from desktop_ui import Desktop

        host = main.Host.__new__(main.Host)
        host.current = host.ending = host.error = host.confirm = host.drag = host.pressed = False
        host.page, host.pages, host.ui = 0, {}, Desktop()
        host.pixels = []
        host.standby = Mock(paused=None)
        host.screen, host.image = Mock(), Mock()
        host.buffer = None
        host.apps = [
            dict(id=str(i), name="入口 " + str(i), managed=False, icon="") for i in range(17)
        ]
        host.overlay = overlay.Overlay({}, clock=lambda: self.now)
        host.overlay.desktop = host.overlay_page
        with patch.object(main, "update_status"), patch.object(host, "choose") as choose:
            host.home()
            host.overlay_touch(host.overlay.x, host.overlay.y, 1)
            self.now += 0.75
            host.overlay_touch(0, 0, 0)
            host.overlay_tick()
            for x, y in ((400, 31), (541, 422), (541, 422), (74, 112), (477, 411)):
                host.overlay_touch(x, y, 1)
                host.overlay_touch(0, 0, 0)
                host.overlay_tick()
                host.overlay.lens.local.clock = lambda: self.now
            for _ in range(3):
                self.now += 0.55
                host.overlay_tick()
            self.assertEqual(host.page, 2)
            self.assertEqual(host.overlay.lens.local.phase, "found")
            self.assertEqual(host.ui.tap(87, 168), "16")
            self.assertNotEqual(host.visible_buffer, host.buffer)
            host.overlay_touch(87, 168, 1)
            host.overlay_touch(87, 168, 0)
            self.assertFalse(host.overlay.active)
            choose.assert_not_called()

    def test_desktop_unexpected_view_requires_manual_restart(self):
        pager = Mock(return_value=(0, tuple((str(i), str(i)) for i in range(12)), ()))
        guide = routine.Routine("pineadesk", self.initial, pager, clock=lambda: self.now)
        for x, y in ((550, 424), (76, 108), (475, 420)):
            guide.touch(x, y, 1, self.initial)
            guide.touch(x, y, 0, self.initial)
        pager.return_value = None
        self.now += 1
        guide.poll()
        self.assertEqual(guide.phase, "halt")
        self.assertTrue(all(c.args == (0,) for c in pager.call_args_list))

    def test_every_trial_requires_confirmation_and_a_new_picture(self):
        for name in session.EXPERIMENTAL:
            self.lens.start(name, *self.initial)
            self.assertEqual(self.click(400, 31), routine.ZERO)
            self.assertEqual(self.lens.chain, 3)
            self.assertEqual(self.click(230, 228), routine.ZERO)
            self.assertEqual(self.click(542, 319), (320, 240, 1))
            self.lens.lift = 0
            self.assertEqual(self.lens.touch(*routine.ZERO), (320, 240, 0))
            self.lens.present(*menu(1))
            self.lens.due = 0
            self.lens.poll()
            self.assertEqual(self.lens.mode, "preview")
            self.assertEqual(self.lens.chain, 2)
            self.assertIsNone(self.lens.point)
            self.assertEqual(self.click(542, 319), routine.ZERO)

    def test_still_screen_stops_guided_sequence(self):
        self.lens.start("imu_ahrs", *self.initial)
        self.click(400, 31)
        self.click(230, 228)
        self.assertEqual(self.click(542, 319), (320, 240, 1))
        self.lens.lift = 0
        self.assertEqual(self.lens.touch(*routine.ZERO), (320, 240, 0))
        self.lens.due = 0
        self.lens.poll()
        self.assertEqual(self.lens.chain, 0)
        self.assertIsNone(self.lens.point)

    def test_drag_off_consent_is_not_permission(self):
        self.lens.touch(493, 421, 1)
        self.lens.touch(204, 200, 1)
        self.lens.touch(0, 0, 0)
        self.assertEqual(self.plan.phase, "confirm")
        self.assertEqual(self.tick(menu(), 1), routine.ZERO)


if __name__ == "__main__":
    unittest.main()
