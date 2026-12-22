"""Offline FFI and Python parity checks. No network, hardware, or task dispatch."""

from itertools import product
from pathlib import Path
import gc
import sys
import unittest

if __name__ == "__main__":
    if sys.argv[1:] == ["--installed"]:
        sys.argv.pop()
        sys.path.insert(0, "/opt/pineacam/apps16/sdk")
    else:
        root = Path(__file__).resolve().parent
        sys.path[:0] = [str(root), str(root.parents[4] / "frameworks/PineaSDK/app")]

from sdk_native import Runner
from sdk_flow import validate


class Bridge(unittest.TestCase):
    def test_all_short_plans_match_fallback(self):
        tokens = (
            "home",
            "pet",
            "camera",
            "snap",
            "photos",
            "view",
            "settings",
            "read",
            "brightness:10",
            "brightness:100",
            "brightness:9",
            "unknown",
        )
        for length in (2, 3, 4):
            for steps in product(tokens, repeat=length):
                try:
                    validate(list(steps))
                except ValueError:
                    expected = False
                else:
                    expected = True
                try:
                    p = Runner(steps, 0)
                except ValueError:
                    self.assertFalse(expected, steps)
                else:
                    self.assertTrue(expected, steps)
                    p.close()

    def test_bounded_inputs(self):
        for bad in (
            None,
            "home,pet",
            [],
            ["camera"],
            ["home", "pet"] * 5,
            ["camera", "snap,home"],
            ["camera", None],
            ["home", "pet\0"],
            ["settings", "brightness:12345"],
            ["camera", "拍照"],
            ["camera", "snap", "camera", "snap"],
        ):
            with self.assertRaises(ValueError):
                Runner(bad, 0)
        for value in (-1, 1 << 64, False, 5.1):
            with self.assertRaises(ValueError):
                Runner(["camera", "snap"], value)

    def test_read_only_after_observable_page(self):
        for name in ("settings", "camera", "home"):
            p = Runner([name, "read"], 0)
            self.assertEqual(p.ack(name, 1), 1)
            self.assertEqual(p.begin(2), 1)
            self.assertEqual(p.ack("read", 3), 2)
            self.assertEqual(p.status(4), 1)
            self.assertLess(p.ack("read", 5), 0)
            p.close()
        for plan in (
            "camera,read,snap",
            "home,pet,read",
            "settings,brightness:10,read",
            "read,home",
            "camera,snap,read",
            "camera,snap,photos,view,read",
        ):
            with self.assertRaises(ValueError):
                Runner(plan.split(","), 0)

    def test_receipts(self):
        steps = ["camera", "snap", "photos", "view", "settings", "brightness:97", "home", "pet"]
        p = Runner(steps, 100)
        self.assertEqual(p.current(7), 7)
        self.assertEqual(p.current(-1), -1)
        self.assertEqual(p.current(1 << 32), -1)
        for i, step in enumerate(steps):
            self.assertEqual(p.status(100 + i), 0)
            self.assertEqual(p.current(), i)
            self.assertEqual(p.begin(100 + i), i)
            self.assertEqual(p.ack(step, 100 + i), i + 1)
        self.assertEqual(p.status(110), 1)
        self.assertEqual(p.current(), -1)
        self.assertLess(p.ack("pet", 112), 0)
        p.cancel()
        self.assertEqual(p.status(114), 1)
        p.close()
        p.close()
        self.assertEqual(p.status(114), -1)

    def test_lost_unknown_and_late_writes_stop(self):
        for bad in ("", None, "照片", "photo", "snap\0", "camera", "snap,home", "x" * 1000):
            p = Runner(["camera", "snap"], 10)
            self.assertEqual(p.ack("camera", 10), 1)
            self.assertEqual(p.begin(20), 1)
            self.assertEqual(p.ack(bad, 30), -3)
            self.assertEqual(p.ack("snap", 40), -3)
            self.assertEqual(p.begin(50), -3)
            p.close()
        p = Runner(["camera", "snap"], 1)
        self.assertEqual(p.ack("camera", 2), 1)
        self.assertEqual(p.begin(2), 1)
        self.assertEqual(p.begin(2), -4)
        self.assertEqual(p.status(3), -4)
        p.close()
        p = Runner(["camera", "snap"], 1)
        self.assertEqual(p.ack("camera", 2), 1)
        self.assertEqual(p.begin(2), 1)
        self.assertEqual(p.status(35001), 0)
        self.assertEqual(p.ack("snap", 35002), -2)
        self.assertEqual(p.status(35002), -2)
        p.close()
        p = Runner(["home", "pet"], 0)
        self.assertEqual(p.status(1), 0)
        self.assertEqual(p.status(0), -2)
        p.close()

    def test_handle_capacity_and_reclaim(self):
        gc.collect()
        plans = [Runner(["home", "pet"], 0) for _ in range(16)]
        with self.assertRaises(ValueError):
            Runner(["home", "pet"], 0)
        old = plans.pop()
        old.cancel()
        self.assertEqual(old.status(1), -5)
        old.close()
        replacement = Runner(["camera", "snap"], 10)
        self.assertEqual(old.status(10), -1)
        self.assertEqual(replacement.status(10), 0)
        plans.clear()
        gc.collect()
        plans.extend(Runner(["home", "pet"], 0) for _ in range(15))
        for p in plans:
            p.close()
        replacement.close()


if __name__ == "__main__":
    unittest.main()
