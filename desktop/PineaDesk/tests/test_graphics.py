"""Do not depend on MaixPy, a display or the native extension."""

from pathlib import Path
from types import SimpleNamespace as NS
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
from shell_core import Graphics
from shade import Sheet


class PlaneTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.lib = Mock()
        self.g = Graphics(self.lib, self.state)
        self.window = Mock(state=[0] * 8)
        self.h = Mock(graphics=self.g, visible_buffer=b"base")
        self.sheet = Sheet(self.h, Mock(), self.window)
        self.a = bytes(640 * 480 * 3)
        self.sheet.pixels = self.a

    def test_cache_valid_for_identity_only(self):
        self.sheet.present(130)
        self.sheet.present(280)
        b = bytes(bytearray(self.a))
        self.sheet.pixels = b
        self.sheet.present(480)
        self.assertEqual(
            self.lib.pinea_window_show.call_args_list,
            [
                call(self.a, len(self.a), 130, True),
                call(self.a, len(self.a), 280, False),
                call(b, len(b), 480, True),
            ],
        )
        self.assertEqual(self.g.rows, 480)
        self.assertIs(self.g.active, b)
        self.h.show_panel.assert_not_called()
        self.window.compose.assert_not_called()
        self.sheet.bind()
        self.sheet.bind()
        self.assertEqual(self.g.rows, 0)
        self.assertIsNone(self.g.active)
        self.lib.pinea_window_clear.assert_called_once()

    def test_lost_lease_retires_plane_and_paints_same_frame(self):
        self.lib.pinea_window_show.side_effect = [1, 0]
        self.sheet.present(20)
        self.sheet.present(310)
        self.assertFalse(self.g.plane)
        self.assertIsNone(self.g.active)
        self.assertEqual(self.g.rows, 0)
        self.lib.pinea_window_clear.assert_called_once()
        self.window.compose.assert_called_once_with(b"base", self.a, 310)
        self.h.show_panel.assert_called_once_with(self.window.compose.return_value)
        self.sheet.present(480)
        self.assertEqual(self.lib.pinea_window_show.call_count, 2)
        self.h.show_panel.assert_called_with(self.a)

    def test_rejects_bad_geometry_and_mutable_input(self):
        for pixels, rows in [(self.a, 481), (self.a, 0), (self.a[:-1], 1), (bytearray(self.a), 1)]:
            self.assertFalse(Graphics(self.lib, self.state).show(pixels, rows))
        self.lib.pinea_window_show.assert_not_called()

    def test_independent_switches(self):
        (self.state / "strict-vo").touch()
        g = Graphics(self.lib, self.state)
        g.idle(True)
        self.assertTrue(g.show(self.a, 479))
        self.lib.pinea_display_idle.assert_not_called()
        g.clear()
        (self.state / "strict-vo").unlink()
        (self.state / "strict-plane").touch()
        g = Graphics(self.lib, self.state)
        g.idle(True)
        self.assertFalse(g.show(self.a, 480))
        self.lib.pinea_stats_sample.assert_called_once()
        self.assertEqual(self.lib.pinea_display_idle.call_args_list, [call(True), call(False)])
        self.lib.pinea_window_show.assert_called_once()


if __name__ == "__main__":
    unittest.main()
