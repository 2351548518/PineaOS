"""Exercise only the host boundary. No Maix libraries or devices are used."""

from enum import Enum
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import main


class Status(Enum):
    OK = 0
    UNSUPPORTED = -1


class FixedScanout(unittest.TestCase):
    def setUp(self):
        state = patch.object(main, "STATE")
        self.flag = state.start().__truediv__.return_value
        self.flag.exists.return_value = False
        self.addCleanup(state.stop)
        safe = patch.object(main, "SAFE", False)
        safe.start()
        self.addCleanup(safe.stop)
        h = self.host = main.Host.__new__(main.Host)
        h.image = SimpleNamespace(
            Fit=SimpleNamespace(FIT_FILL=0),
            Format=SimpleNamespace(FMT_RGB888=3, FMT_RGBA8888=4),
            from_bytes=self.frame,
        )
        h.screen = SimpleNamespace(
            width=Mock(return_value=640),
            height=Mock(return_value=480),
            show=Mock(return_value=Status.OK),
        )
        h.scan_fit = h.fixed_fit(h.screen, h.image)

    def frame(self, w, h, channels, raw, copy):
        self.assertEqual((w, h, copy, len(raw)), (640, 480, False, 640 * 480 * channels))
        return raw

    def test_same_size_only(self):
        h = self.host
        self.assertEqual(h.scan_fit, 0)
        main.STATE.__truediv__.assert_called_with("strict-fit")
        for w, height in ((640, 481), (641, 480), (480, 640), (0, 0)):
            h.screen.width.return_value, h.screen.height.return_value = w, height
            self.assertIsNone(h.fixed_fit(h.screen, h.image))

    def test_safe_old_or_unavailable_sdk(self):
        h = self.host
        with patch.object(main, "SAFE", True):
            self.assertIsNone(h.fixed_fit(h.screen, h.image))
        self.flag.exists.return_value = True
        self.assertIsNone(h.fixed_fit(h.screen, h.image))
        self.flag.exists.return_value = False
        self.assertIsNone(h.fixed_fit(h.screen, SimpleNamespace()))
        self.assertIsNone(h.fixed_fit(None, None))
        h.screen.width.side_effect = RuntimeError("display not ready")
        self.assertIsNone(h.fixed_fit(h.screen, h.image))

    def test_zero_fit_cached_and_source_preserved(self):
        h = self.host
        for op, channels in ((b"R", 3), (b"Q", 4)):
            raw = bytes(range(256)) * (640 * 480 * channels // 256)
            h.output(op, raw)
            self.assertIs(h.buffer, raw)
            self.assertIs(h.screen.show.call_args.args[0], raw)
            self.assertEqual(h.screen.show.call_args.args[1:], (0,))
        self.assertEqual(h.screen.show.call_count, 2)
        self.assertEqual(h.screen.width.call_count, 1)
        self.assertEqual(h.screen.height.call_count, 1)
        self.assertEqual(self.flag.exists.call_count, 1)

    def test_panel_hides_but_does_not_discard_client_updates(self):
        h = self.host
        h.controls = SimpleNamespace(visible=True)
        panel = bytes(640 * 480 * 3)
        h.show_panel(panel)
        source = bytes(640 * 480 * 4)
        h.output(b"Q", source)
        h.screen.show.assert_called_once_with(panel, 0)
        self.assertIs(h.panel_frame, panel)
        self.assertIs(h.buffer, source)
        h.controls.visible = False
        h.output(h.format, h.buffer)
        self.assertIs(h.screen.show.call_args.args[0], source)
        self.assertEqual(h.screen.show.call_args.args[1:], (0,))

    def test_unsupported_fit_retries_once_then_disables_for_host(self):
        h = self.host
        for failure in (
            TypeError("incompatible"),
            RuntimeError("rejected"),
            Status.UNSUPPORTED,
            -5,
        ):
            with self.subTest(failure=failure):
                h.scan_fit = 0
                h.screen.show = Mock(side_effect=[failure, Status.OK, Status.OK])
                frame = object()
                h.present_fixed(frame)
                h.present_fixed(frame)
                self.assertIsNone(h.scan_fit)
                self.assertEqual(
                    [c.args for c in h.screen.show.call_args_list], [(frame, 0), (frame,), (frame,)]
                )

    def test_default_errors_are_not_swallowed(self):
        h = self.host
        h.screen.show.side_effect = RuntimeError("display lost")
        with self.assertRaisesRegex(RuntimeError, "display lost"):
            h.present_fixed(object())
        self.assertEqual(h.screen.show.call_count, 2)
        self.assertIsNone(h.scan_fit)


if __name__ == "__main__":
    unittest.main()
