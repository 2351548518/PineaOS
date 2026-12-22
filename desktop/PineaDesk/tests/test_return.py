"""Regression for the desktop-only idle state and the optional generic preload."""

import sys
from pathlib import Path
from types import SimpleNamespace as Options
from unittest.mock import Mock, patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main


class ReturnPolicy(unittest.TestCase):
    def setUp(self):
        host = self.host = main.Host.__new__(main.Host)
        host.ending = False
        host.ui = Options(warm=True, light=False)
        self.handle = object()
        self.pool = host.standby = Options(
            after=12,
            reason="",
            paused=None,
            spare=None,
            memory=Mock(return_value=230),
            maintain=Mock(side_effect=lambda on: setattr(self.pool, "spare", self.handle)),
        )

    def test_one_generic_client(self):
        self.assertIs(self.host.prime_return(12), self.handle)
        self.assertIsNone(self.host.prime_return(20))
        self.pool.maintain.assert_called_once_with(True)

    def test_camera_preserves_only_compressed_artwork(self):
        class Cold:
            pass

        h = self.host
        h.page = 0
        h.core = Options(ColdImage=Cold)
        h.home_image = object()
        h.pixels = [(h.home_image, b"rgb")]
        h.openings = {"camera": Cold(), "other": object()}
        h.pages = {
            (0,): (h.home_image, []),
            (1,): (Cold(), []),
            (2,): (Cold(), []),
            (-1,): (object(), []),
        }
        h.release_animation(keep_compressed=True)
        self.assertFalse(h.pixels)
        self.assertEqual(list(h.openings), ["camera"])
        self.assertEqual(list(h.pages), [(0,), (1,)])
        h.release_animation()
        self.assertEqual(list(h.pages), [(0,)])
        self.assertFalse(h.openings)

    def test_at_capacity_one_card_per_idle_slot(self):
        h = self.host
        h.page = 0
        h.ui = Options(warm=True, settings=False, pages=1, theme=None)
        h.standby = Mock(paused=None, reason="")
        h.paused_tile = False
        h.calibrate = Mock()
        h.controls = Options(warmed=True)
        h.openings = {k: object() for k in range(3)}
        h.apps = [
            dict(id=n, managed=True) for n in ("minicpm_go", "benchmark", "settings", "camera")
        ]

        def add(item, prefetch):
            self.assertTrue(prefetch)
            h.openings.pop(next(iter(h.openings)))
            h.openings[h.card_key(item)] = object()

        h.card = Mock(side_effect=add)
        with (
            patch.object(main.pacing, "release_heap") as trim,
            patch.object(main.time, "time", return_value=106),
        ):
            for i in range(5):
                h.prefetch_at = 0
                h.prefetch()
                self.assertEqual(h.card.call_count, min(i + 1, 3))
                self.assertEqual(len(h.openings), 3)
            self.assertEqual([k[0] for k in h.openings], ["minicpm_go", "benchmark", "camera"])
            trim.assert_called_once_with()

    def test_guards(self):
        for owner, key, value in [
            (self.pool, "reason", "busy"),
            (self.pool, "paused", object()),
            (self.host.ui, "light", True),
            (self.host.ui, "warm", False),
            (self.host, "ending", True),
        ]:
            with patch.object(owner, key, value):
                self.assertIsNone(self.host.prime_return(15))
        self.assertIsNone(self.host.prime_return(11))
        self.pool.memory.return_value = 219
        self.assertIsNone(self.host.prime_return(12))
        self.pool.memory.side_effect = OSError()
        self.assertIsNone(self.host.prime_return(12))
        self.pool.maintain.assert_not_called()

    def test_static_and_fully_covered_home_only(self):
        h = self.host
        h.wm = h.pressed = h.pull = h.drag = h.queued = h.overlay = h.buddy = h.current = None
        h.core = Mock()
        h.graphics = Mock()
        s = h.controls = Options(
            source=None, notified=True, busy=True, moving=False, s=[0], rows=480
        )
        h.wait_desktop(85)
        h.graphics.idle.assert_called_once_with(True)
        for owner, key, value in [
            (s, "rows", 479),
            (s, "moving", True),
            (s, "source", "app"),
            (s, "s", [2]),
            (s, "notified", False),
            (h, "current", object()),
            (h, "pressed", True),
            (h, "queued", "launch"),
        ]:
            with patch.object(owner, key, value):
                h.wait_desktop(85)
                h.graphics.idle.assert_called_with(False)
        h.wait_desktop(7)
        h.graphics.idle.assert_called_with(False)


if __name__ == "__main__":
    unittest.main()
