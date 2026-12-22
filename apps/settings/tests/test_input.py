"""Synthetic keyboard input only. No radio, credentials, or display access."""

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import settings_adapter
import settings_wireless as wifi


class EditStrip(unittest.TestCase):
    def setUp(self):
        clock = patch.object(wifi.time, "monotonic", return_value=12.0)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.w = wifi.Wireless()
        self.addCleanup(self.w.close)
        self.w.stage = "edit"
        self.w.expiry = 45.0
        self.adapter = settings_adapter.SettingsAdapter()
        self.adapter._wifi = self.w

    def strip(self, start, count):
        w, h, raw = self.adapter.media(f"@wifi-edit/{start}", 16 * count, 32, False)
        self.assertEqual((w, h, len(raw)), (16 * count, 32, 16 * count * 32 * 3))
        self.assertIsInstance(raw, bytes)
        return raw

    def test_bounds_and_canonical_path(self):
        self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
        self.w.secret.extend(b"x" * 63)
        for path in (
            "@wifi-edit",
            "@wifi-edit/",
            "@wifi-edit/-1",
            "@wifi-edit/01",
            "@wifi-edit/ 0",
            "@wifi-edit/+0",
            "@wifi-edit/0\n",
            "@wifi-edit/0/1",
            "@wifi-edit/63",
            "@wifi-edit/０",
            "@wifi-edit/0?x",
            "@wifi",
            "other/0",
            None,
            b"@wifi-edit/0",
        ):
            with self.subTest(path=path):
                self.assertIsNone(self.w.media(path, 16, 32))
        for w, h in [
            (0, 32),
            (-16, 32),
            (15, 32),
            (17, 32),
            (432, 32),
            (16, 31),
            (16, 33),
            (16.0, 32),
        ]:
            self.assertIsNone(self.w.media("@wifi-edit/0", w, h))
        self.assertIsNone(self.w.media("@wifi-edit/38", 26 * 16, 32))
        self.w.secret[0] = 0
        self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))

    def test_long_input_and_backspace(self):
        self.w.secret.extend(range(32, 95))
        full = self.strip(37, 26)
        for col in (0, 1, 12, 25):
            cell = self.strip(37 + col, 1)
            offset = col * 48
            self.assertTrue(
                cell == b"".join(full[i : i + 48] for i in range(offset, len(full), 26 * 48))
            )
        self.assertEqual(self.w.request("delete"), ("wifi", "length 62"))
        self.assertIsNone(self.w.media("@wifi-edit/37", 416, 32))
        self.assertTrue(self.strip(36, 26) != full)

    def test_all_printable_keys_are_distinct_and_space_has_a_marker(self):
        cells = set()
        for code in range(32, 127):
            self.w.secret.clear()
            self.w.request(f"key {code}")
            raw = self.strip(0, 1)
            empty = bytes.fromhex("204557") * (16 * 32)
            self.assertTrue(raw != empty)
            if code == 32:
                self.assertTrue(raw[: 20 * 48] == empty[: 20 * 48])
                self.assertTrue(raw[20 * 48 :] != empty[20 * 48 :])
            cells.add(raw)
        self.assertEqual(len(cells), 95)

    def test_middle_edits_return_only_length_and_caret(self):
        self.w.secret.extend(b"fakeonly")
        with patch.object(wifi, "_send", side_effect=AssertionError("unexpected radio request")):
            self.assertEqual(self.adapter.request("wifi", "insert 8 4 32"), ("wifi", "edited 9 5"))
            self.assertEqual(self.w.secret, b"fake only")
            self.assertEqual(self.w.request("erase 9 4"), ("wifi", "edited 8 4"))
            self.assertEqual(self.w.secret, b"fakeonly")
            self.assertEqual(self.w.request("insert 8 0 126"), ("wifi", "edited 9 1"))
            self.assertEqual(self.w.request("erase 9 8"), ("wifi", "edited 8 8"))
            self.assertEqual(self.w.secret, b"~fakeonl")
            self.assertEqual(self.w.request("continue"), ("wifi", "confirm"))
            self.assertIsNone(self.w.media("@wifi-edit/0", 128, 32))
            self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
            self.assertFalse(self.w.secret)

    def test_invalid_and_stale_middle_edits_are_no_ops(self):
        self.w.secret.extend(b"demo")
        for invalid in (
            "erase 5 1",
            "erase 4 4",
            "erase 4 1 32",
            "erase 4 -1",
            "erase 04 0",
            "insert 4 5 65",
            "insert 3 1 65",
            "insert 4 0 31",
            "insert 4 0 127",
            "insert 4 0 65\n",
            "insert 4 1 ６５",
            "insert 4 1",
        ):
            self.assertEqual(self.w.request(invalid), ("wifi", "length 4"))
            self.assertEqual(self.w.secret, b"demo")
        self.w.secret.extend(b"x" * 59)
        self.assertEqual(self.w.request("insert 63 0 65"), ("wifi", "length 63"))
        self.assertEqual(self.w.secret, b"demo" + b"x" * 59)

    def test_confirm_qr_and_expiry_never_expose_input(self):
        self.w.secret.extend(b"synthetic")
        for stage in ("", "list", "scan", "qr", "confirm", "save", "connecting", "result"):
            self.w.stage = stage
            self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
        self.w.stage = "edit"
        self.now.side_effect = [44.0, 45.0]
        self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
        self.now.side_effect = None
        self.now.return_value = 45.0
        self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
        self.assertEqual(self.w.read(), ("wifi", "result expired"))
        self.assertFalse(self.w.secret)

    def test_pixels_only_no_echo_cache_or_network(self):
        key = b"Ab3 fake!"
        stream = io.StringIO()
        masks = wifi._keyboard_masks()
        before = tuple(m.tobytes() for m in masks)
        with (
            contextlib.redirect_stdout(stream),
            contextlib.redirect_stderr(stream),
            patch.object(wifi, "_send", side_effect=AssertionError("unexpected radio request")),
        ):
            for n, code in enumerate(key, 1):
                self.assertEqual(self.w.request(f"key {code}"), ("wifi", f"length {n}"))
            strip = self.strip(0, len(key))
            self.assertNotIn(key, strip)
            self.assertIsNone(self.w._preview)
            self.assertEqual(self.w.request("continue"), ("wifi", "confirm"))
            self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
            self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertFalse(self.w.secret)
        self.assertFalse(stream.getvalue())
        self.assertIs(masks, wifi._keyboard_masks())
        self.assertTrue(before == tuple(m.tobytes() for m in masks))
        self.assertEqual(wifi._keyboard_masks.cache_info().currsize, 1)


if __name__ == "__main__":
    unittest.main()
