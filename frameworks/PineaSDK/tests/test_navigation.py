"""Host-side protocol tests for all SDK pages. No native or camera dependency."""

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

SDK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SDK / "app"), str(SDK), str(SDK / "tests")]
import pinea_runtime as rt
from build import APPS
from navigation_checks import LEFT, RIGHT, CANCEL, contact


def page(name):
    p = rt.Application.__new__(rt.Application)
    p.name, p.press, p.result = name, None, None
    p.event = Mock()
    return p


class EdgeContract(unittest.TestCase):
    def test_both_inward_swipes_use_opcode_four_on_every_page(self):
        self.assertEqual(rt.BACK_INPUT, 1)
        self.assertEqual(len(APPS), 51)
        self.assertEqual(set(APPS), set(rt.CLIENTS) | {"settings", "photos"})
        for name in APPS:
            for stroke in (LEFT, RIGHT):
                with self.subTest(name=name, stroke=stroke):
                    instance = page(name)
                    contact(instance, stroke, rt._standalone_edge)
                    instance.event.assert_called_once_with(4)
                    self.assertIsNone(instance.result)
                    self.assertIsNone(instance.press)

    def test_canceled_bezel_drag_cannot_turn_into_a_tap_hold_or_swipe(self):
        for name in ("photos", "settings", "mouse", "self_learn_tracker"):
            for stroke in (
                CANCEL,
                [(4, 45, 1), (25, 45, 1), (4, 45, 1), (0, 0, 0)],
                [(635, 45, 1), (552, 195, 1), (0, 0, 0)],
                [(288, 463, 1), (290, 423, 1), (0, 0, 0)],
            ):
                with self.subTest(name=name, stroke=stroke):
                    p = page(name)
                    contact(p, stroke, rt._standalone_edge)
                    p.event.assert_not_called()
                    self.assertIsNone(p.result)
                    self.assertIsNone(p.press)

    def test_inner_swipes_are_not_back(self):
        p = page("photos")
        contact(p, [(22, 242, 1), (160, 244, 1), (0, 0, 0)], rt._standalone_edge)
        p.event.assert_called_once_with(3, 22, 242, 138, 2)
        p.event.reset_mock()
        contact(p, [(617, 245, 1), (358, 247, 1), (0, 0, 0)], rt._standalone_edge)
        p.event.assert_called_once_with(3, 617, 245, -259, 2)

    def test_bottom_goes_home_and_stationary_edge_tap_works(self):
        p = page("settings")
        contact(p, [(325, 465, 1), (327, 377, 1), (0, 0, 0)], rt._standalone_edge)
        p.event.assert_not_called()
        self.assertEqual(p.result, "home")
        p = page("photos")
        contact(p, [(19, 131, 1), (21, 131, 1), (0, 0, 0)], rt._standalone_edge)
        p.event.assert_called_once_with(1, 19, 131)

    def test_back_cancels_any_drag_without_fabricating_tap(self):
        for name in ("mouse", "self_learn_tracker", "benchmark"):
            p = page(name)
            p.touch(250, 207, True)
            p.touch(357, 252, True)
            p.event.reset_mock()
            p.back()
            p.touch(0, 0, False)
            self.assertIsNone(p.press)
            self.assertIsNone(p.end)
            self.assertEqual(p.travel, 0)
            calls = p.event.call_args_list
            self.assertEqual(calls[-1].args, (4,))
            if name != "benchmark":
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0].args, (5,))
                self.assertEqual(calls[0].kwargs["data"], b"drag\n")
            else:
                self.assertEqual(len(calls), 1)


class ManagedReads(unittest.TestCase):
    def exercise(self, name, wait):
        received = []

        class Client(rt.Application):
            def __init__(self, name, screen):
                self.name = name
                self.press = self.result = None
                self.adapter = None
                self.dirty = False

            def poll(self):
                pass

            def frame(self, borrowed=False):
                return b''

            def event(self, op, *args, **kwargs):
                received.append(op)
                if op == 4:
                    self.result = "home"

            def close(self):
                pass

        frames = [0]

        class Touch:
            pending = False

            def read(self):
                frames[0] += 1
                if frames[0] > 19:
                    raise AssertionError("No back event")
                self.pending = not wait
                return 0, 0, 0

            def read_quiet(self):
                if not wait:
                    raise AssertionError("Unexpected quiet read")
                self.pending = True
                return 0, 0, 0

            def pop_back(self):
                flag, self.pending = self.pending, False
                return flag

        screen = NS(pinea_rgb=True, show_rgb=lambda raw: None)
        stub = NS(
            app=NS(need_exit=lambda: False),
            image=None,
            display=NS(Display=lambda: screen),
            touchscreen=NS(TouchScreen=Touch),
        )
        with (
            patch.dict(sys.modules, {"maix": stub}),
            patch.object(rt, "Application", Client),
            patch.object(rt, "time", NS(sleep=lambda t: None)),
        ):
            self.assertEqual(rt.run_direct(name), "home")
        self.assertEqual(received, [4])
        self.assertEqual(frames[0], 16 if wait else 1)

    def test_ordinary_read_all_managed_pages(self):
        for name in sorted(rt.CLIENTS):
            with self.subTest(name=name):
                self.exercise(name, False)

    def test_low_power_read_has_identical_back_semantics(self):
        for name in sorted(rt.CLIENTS - rt.CAMERAS - {"imu_ahrs"}):
            with self.subTest(name=name):
                self.exercise(name, True)


if __name__ == "__main__":
    unittest.main()
