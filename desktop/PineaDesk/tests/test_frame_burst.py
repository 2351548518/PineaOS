"""Short repeated-camera preload and quiet home handoff boundaries."""

import sys, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main


class BurstPolicy(unittest.TestCase):
    def setUp(self):
        h = self.h = main.Host.__new__(main.Host)
        h.ending = False
        h.ui = NS(warm=True, light=False)
        p = self.p = h.standby = NS(
            after=0, paused=None, reason="", spare=None, memory=Mock(return_value=280)
        )
        p.maintain = Mock(side_effect=lambda on: setattr(p, 'spare', object()))

    def test_stricter_than_normal(self):
        with patch.object(main.pacing, "temperature", return_value=50) as t:
            for k, v in [("light", True), ("warm", False)]:
                with patch.object(self.h.ui, k, v):
                    self.assertIsNone(self.h.prime_return(1, burst=True))
            self.p.memory.return_value = 271
            self.assertIsNone(self.h.prime_return(1, burst=True))
            self.p.memory.return_value = 272
            for temp in (None, 62, 74):
                t.return_value = temp
                self.assertIsNone(self.h.prime_return(1, burst=True))
            self.p.maintain.assert_not_called()
            t.return_value = 61.9
            self.assertIsNotNone(self.h.prime_return(1, burst=True))
            self.assertIsNone(self.h.prime_return(2, burst=True))
            self.p.maintain.assert_called_once_with(True)

    def test_release_skips_automatic_camera_only(self):
        h = self.h
        h.buddy = b = Mock(sensor=None, opened=False, lens_request=False)
        h.companion_allowed = Mock(return_value=True)
        h.band = Mock(return_value=None)
        h.drag = h.pressed = h.pull = h.rising = h.wait_lift = False
        h.home_image = None
        h.camera_release = Mock(is_alive=Mock(return_value=False))
        with patch.object(main.time, "monotonic", return_value=15) as clock:
            h.companion_tick()
            clock.return_value = 15.54
            h.companion_tick()
            b.tick.assert_not_called()
            b.opened = True
            b.picture.return_value = None
            h.companion_tick()
            b.tick.assert_called_once()
            b.opened = False
            clock.return_value = 15.56
            h.companion_tick()
            self.assertEqual(b.tick.call_count, 2)
