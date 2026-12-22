"""Offline Settings touch ABI and real desktop pet path, with no device or network."""

import ctypes as C
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT.parents[1] / "desktop/PineaDesk/app")]
import pinea_runtime as rt
import sdk_controls as controls
import buddy


class SettingsABI:
    """Only the two expected hit regions of Settings::tap, no direct requests."""

    def __init__(self):
        self.taps = []
        self.display = False
        self.reads = []

    def pd_start(self, name, size):
        return 1

    def pd_close(self, handle):
        pass

    def pd_event(self, handle, op, x, y, dx, dy, now, data, size, out):
        if op == 1:
            self.taps.append((x, y))
            if not self.display and 426 <= x < 623 and 89 <= y < 155:
                self.display = True
                reply = b"request\nbrightness\nread"
            elif self.display and 32 <= x < 609 and 174 <= y < 250:
                n = 10 + (min(max(0, x - 48), 544) * 90 + 272) // 544
                reply = f"request\nbrightness\n{n}".encode()
            else:
                raise AssertionError("Unexpected tap")
        elif op == 5:
            self.reads.append(data)
            reply = b"redraw"
        elif op == 4:
            self.display = False
            reply = b"redraw"
        else:
            raise AssertionError("Unexpected entry point")
        self.payload = C.create_string_buffer(reply)
        C.cast(out, C.POINTER(rt.P))[0] = C.addressof(self.payload)
        return len(reply)


class BrightnessTests(unittest.TestCase):
    def setUp(self):
        self.screen = NS(
            get_backlight=Mock(side_effect=lambda: self.value),
            set_backlight=Mock(side_effect=lambda n: setattr(self, "value", n)),
        )
        self.value = 43
        self.lib = SettingsABI()
        with patch.object(rt, "_lib", return_value=self.lib):
            self.page = rt.Application("settings", self.screen, NS())
        self.addCleanup(self.page.close)

    def test_real_touch_with_confirmed_readback(self):
        self.assertEqual(controls.enter_display(self.page), 43)
        self.assertEqual(controls.set_brightness(self.page), 70)
        self.assertEqual(self.lib.taps, [(505, 122), (411, 207)])
        self.assertEqual(self.lib.reads, [b"brightness\n43", b"brightness\n70"])
        self.assertEqual(self.screen.get_backlight.call_count, 3)
        self.screen.set_backlight.assert_called_once_with(70.0)
        self.assertIsNone(self.page.press)

    def test_full_track_and_invalid_values(self):
        controls.enter_display(self.page)
        for value in range(10, 101):
            self.assertEqual(controls.set_brightness(self.page, value), value)
        for value in (-1, 0, 9, 101, 35.0, True, "70", None):
            with self.assertRaises(ValueError):
                controls.set_brightness(self.page, value)
        self.assertEqual(len(self.lib.taps), 92)

    def test_no_slider_before_display_or_after_back(self):
        with self.assertRaises(RuntimeError):
            controls.set_brightness(self.page)
        controls.enter_display(self.page)
        self.page.back()
        with self.assertRaises(RuntimeError):
            controls.set_brightness(self.page)
        self.screen.set_backlight.assert_not_called()

    def test_inactive_page_or_foreign_contact(self):
        for name, value in (
            ("name", "photos"),
            ("handle", None),
            ("result", "home"),
            ("press", (225, 119, 10)),
        ):
            with self.subTest(name=name), patch.object(self.page, name, value):
                with self.assertRaises(RuntimeError):
                    controls.enter_display(self.page)
        self.assertFalse(self.lib.taps)

    def test_ignored_hardware_write_is_not_success(self):
        controls.enter_display(self.page)
        self.screen.set_backlight.side_effect = None
        with self.assertRaises(RuntimeError):
            controls.set_brightness(self.page)

    def test_changed_after_first_readback_is_not_success(self):
        self.screen.get_backlight.side_effect = iter([56, 70, 49])
        controls.enter_display(self.page)
        with self.assertRaises(RuntimeError):
            controls.set_brightness(self.page)

    def test_missing_hardware(self):
        self.screen.get_backlight.side_effect = OSError()
        with self.assertRaises(RuntimeError):
            controls.enter_display(self.page)
        self.screen.set_backlight.assert_not_called()


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fail = Mock(side_effect=AssertionError("Unexpected sensor or model access"))
        self.b = buddy.Buddy(
            Path(tmp.name), camera=fail, reply=fail, voice=fail, clock=lambda: 100.0
        )
        self.host = NS(
            ui=NS(settings=False, banner=("clock", object())),
            buddy=self.b,
            controls=NS(busy=False),
            overlay=NS(busy=False),
            companion_allowed=lambda: True,
            home_image=object(),
            companion_tick=Mock(),
        )

    def test_real_pet_tap(self):
        for mode, status in (("off", "off"), ("local", "busy"), ("cloud", "on")):
            with (
                self.subTest(mode=mode),
                patch.object(self.b, "intercept", wraps=self.b.intercept) as hook,
            ):
                self.b.mode, self.b.status = mode, status
                self.assertTrue(controls.pet_ready(self.host))
                self.assertTrue(controls.pat_pet(self.host))
                self.assertEqual(
                    [call.args for call in hook.call_args_list], [(285, 62, True), (285, 62, False)]
                )
                self.assertEqual(self.b.source, "touch")
                self.assertTrue(self.b.message)
                self.assertIsNone(self.b.contact)
                self.assertFalse(self.b.opened or self.b.lens_request)
        self.assertEqual(self.host.companion_tick.call_count, 3)

    def test_foreground_or_transition_cannot_consume_contact(self):
        for obj, field, value in (
            (self.host, "current", "settings"),
            (self.host, "wait_lift", True),
            (self.host, "pressed", (2, 5)),
            (self.host.controls, "busy", True),
            (self.host.overlay, "busy", True),
            (self.host, "ui", None),
            (self.host.ui, "banner", None),
            (self.host.ui, "settings", True),
            (self.b, "contact", ("open", 320, 61, 90)),
            (self.b, "opened", True),
            (self.b, "sheet", "live"),
        ):
            with self.subTest(field=field), patch.object(obj, field, value, create=True):
                self.assertFalse(controls.pet_ready(self.host))
                with self.assertRaises(RuntimeError):
                    controls.pat_pet(self.host)
                self.assertEqual(getattr(obj, field), value)
        self.host.companion_tick.assert_not_called()

    def test_delayed_press_must_not_open_lens(self):
        self.b.mode, self.b.status = "cloud", "on"
        self.b.clock = Mock(side_effect=[100, 100, 101])
        with self.assertRaises(RuntimeError):
            controls.pat_pet(self.host)
        self.assertIsNone(self.b.contact)
        self.assertFalse(self.b.lens_request or self.b.opened)
        self.host.companion_tick.assert_not_called()

    def test_unconfirmed_gesture_is_not_success(self):
        self.b.pat = Mock()
        with self.assertRaises(RuntimeError):
            controls.pat_pet(self.host)
        self.host.companion_tick.assert_not_called()


if __name__ == "__main__":
    unittest.main()
