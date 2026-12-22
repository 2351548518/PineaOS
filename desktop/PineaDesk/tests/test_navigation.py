import unittest, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from navigation import edge, EdgeFilter, curtain


class NavigationTests(unittest.TestCase):
    def test_curtain_bounds_and_direction(self):
        home = b"A" * (640 * 3 * 480)
        sheet = b"B" * (640 * 3 * 479) + b"C" * (640 * 3)
        self.assertIs(curtain(home, sheet, -1), home)
        self.assertIs(curtain(home, sheet, 490), sheet)
        self.assertEqual(curtain(home, sheet, 1), sheet[-1920:] + home[1920:])
        self.assertEqual(curtain(home, sheet, 240), sheet[-460800:] + home[460800:])

    def test_edges(self):
        for data, expected in [
            ((0, 200, 120, 2), "back"),
            ((627, 50, -89, -4), "back"),
            ((350, 472, 12, -92), "home"),
            ((192, 12, 6, 80), "settings"),
            ((26, 250, 180, -6), None),
            ((80, 373, 2, -270), None),
            ((11, 14, 70, 70), None),
            ((628, 71, -38, 11), None),
        ]:
            self.assertEqual(edge(*data), expected)

    def test_no_press_leak(self):
        log = []
        gate = EdgeFilter(log.append)
        self.assertFalse(gate(7, 94, True)[2])
        self.assertFalse(gate(180, 99, True)[2])
        self.assertFalse(gate(0, 0, False)[2])
        self.assertEqual(log, ["back"])
        self.assertEqual(gate(92, 19, True), (0, 0, 0))
        self.assertEqual(gate(0, 0, False), (92, 19, True))
        self.assertFalse(gate(0, 0, False)[2])
        self.assertEqual(log, ["back"])

    def test_cancelled_drag_is_not_a_tap(self):
        gate = EdgeFilter(self.fail)
        for x, y in [(10, 45), (270, 43), (10, 42)]:
            self.assertFalse(gate(x, y, True)[2])
        self.assertFalse(gate(0, 0, False)[2])
        self.assertIsNone(gate.start)
        self.assertEqual(gate.travel, 0)

    def test_all_reserved_edges_cancel_before_navigating(self):
        for x, y, dx, dy in (
            (20, 172, 16, 0),
            (619, 40, -20, 3),
            (258, 457, 0, -35),
            (117, 21, 0, 22),
        ):
            with self.subTest(start=(x, y)):
                gate = EdgeFilter(self.fail, lambda *event: self.fail(str(event)))
                for event in ((x, y, 1), (x + dx, y + dy, 1), (x, y, 1), (0, 0, 0)):
                    self.assertEqual(gate(*event), (0, 0, 0))
                self.assertIsNone(gate.start)

    def test_edge_jitter_still_replays_original_tap_and_lift(self):
        gate = EdgeFilter(self.fail)
        self.assertEqual(gate(619, 60, 1), (0, 0, 0))
        self.assertEqual(gate(605, 61, 1), (0, 0, 0))
        self.assertEqual(gate(0, 0, 0), (619, 60, True))
        self.assertEqual(gate(0, 0, 0), (0, 0, 0))

    def test_no_capture_after_center(self):
        gate = EdgeFilter(self.fail)
        for xy in [(110, 220), (4, 220), (310, 224)]:
            self.assertEqual(gate(*xy, True), (*xy, True))
        self.assertEqual(gate(0, 0, False), (0, 0, False))
