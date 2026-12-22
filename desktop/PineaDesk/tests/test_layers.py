"""Synthetic layers only. No display, microphone or camera."""

import ctypes as C
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "native"), str(ROOT / "app")]
import native_blit as blit
import overlay
import system_bar as sb
import main


def compose_reference(base, header, pet, status):
    image = bytearray(base)
    if header:
        image[: len(header)] = header
    for origin, runs in [pet or (0, ()), (0, status)]:
        for offset, part in runs:
            start = offset + origin
            image[start : start + len(part)] = part
    return bytes(image)


class Layers(unittest.TestCase):
    def setUp(self):
        blit._patch.cache_clear()
        self.bar = sb.SystemBar()
        self.bar._label = ("voice", "AI")
        self.actor = overlay.Overlay({"skin": 3, "size": 2, "quiet": True})
        self.actor.enter("benchmark")
        self.pic = bytes(range(256)) * (640 * 480 * 3 // 256)
        self.head = self.pic[: 640 * 122 * 3][::-1]

    def test_synthetic_spans_do_not_depend_on_source(self):
        _, before, pet = self.actor.layers(b"R", self.pic)
        self.assertIs(before, self.pic)
        _, other, again = self.actor.layers(b"R", self.pic[::-1])
        self.assertIs(pet[1], again[1])
        self.assertIsNot(before, other)
        a = blit._patch(pet[1])
        self.assertIs(blit._patch(again[1]), a)
        self.assertEqual(blit._patch.cache_info().hits, 1)
        self.assertLess(len(a), 65536)
        self.assertEqual(blit._patch(((4, b"abc"),)), b"\x04\0\0\0\x03\0\0\0abc")
        for i in range(20):
            blit._patch(((i, b"1"),))
        self.assertLessEqual(blit._patch.cache_info().currsize, 4)

    def test_single_pass_reference_and_older_abi(self):
        for op, channels in ((b"R", 3), (b"Q", 4)):
            base = bytes(range(256)) * (640 * 480 * channels // 256)
            for home in (True, False):
                _, _, pet = self.actor.layers(op, base)
                for mask in range(8 if channels == 3 else 4):
                    bar = self.bar if mask & 1 else None
                    patches = pet if mask & 2 else None
                    header = self.head if mask & 4 else None
                    status = sb._spans(self.bar._label, channels, home) if bar else ()
                    expected = compose_reference(base, header, patches, status)
                    for lib in (None, blit._lib):
                        with patch.object(blit, "_lib", lib):
                            actual = sb.compose(
                                op, base, bar, home=home, header=header, pet=patches
                            )
                        self.assertTrue(actual == expected, (op, home, mask))
                        if mask == 0:
                            self.assertIs(actual, base)
            self.assertEqual(base, bytes(range(256)) * (640 * 480 * channels // 256))

    def test_visibility_and_hide(self):
        self.assertIs(sb.compose(b"R", self.pic), self.pic)
        self.actor.until = 2**35
        _, data, pet = self.actor.layers(b"R", self.pic)
        self.assertIsNone(pet)
        self.assertIs(self.pic, data)
        self.assertIsNot(self.pic, sb.compose(b"R", data, self.bar, pet=pet))

    def test_host_fuses_before_display_and_skips_when_covered(self):
        h = main.Host.__new__(main.Host)
        h.bar = self.bar
        h.overlay = self.actor
        h.current = object()
        h.controls = SimpleNamespace(visible=False)
        screen = []
        h.screen = SimpleNamespace(show=screen.append)
        h.image = SimpleNamespace(
            Format=SimpleNamespace(FMT_RGB888=1, FMT_RGBA8888=2),
            from_bytes=lambda width, height, fmt, pixels, copy: pixels,
        )
        with patch.object(sb, "compose", wraps=sb.compose) as render:
            h.output(b"R", self.pic)
            self.assertIs(h.buffer, self.pic)
            self.assertEqual(render.call_count, 1)
            self.assertIsNotNone(render.call_args.kwargs.get("pet"))
            self.assertIs(render.call_args.args[2], self.bar)
            self.assertIs(screen[0], h.visible_buffer)
            _, _, pet = self.actor.layers(b"R", self.pic)
            expected = compose_reference(self.pic, None, pet, sb._spans(self.bar._label, 3, False))
            self.assertTrue(screen[0] == expected)
            h.controls.visible = True
            replacement = self.pic[::-1]
            with patch.object(self.actor, "layers", side_effect=AssertionError("covered pet work")):
                h.output(b"R", replacement)
            self.assertIs(h.buffer, replacement)
            self.assertEqual((render.call_count, len(screen)), (1, 1))

    def test_mocked_one_call_with_scratch_and_direct_allocations(self):
        calls = []

        class Kernel:
            @staticmethod
            def pinea_compose_ui(src, out, n, h, hn, pet, pn, start, bar, bn):
                calls.append((n, hn, pn, start, bn))
                C.memmove(out, src, n)
                return 0

        with patch.object(blit, "_lib", Kernel):
            for api in (None, blit._BYTES_API):
                with patch.object(blit, "_BYTES_API", api):
                    for n in (640 * 480 * 3, 640 * 480 * 4):
                        src = bytes([37]) * n
                        v = blit.compose_ui(src, None, (15, ((0, b"abc"),)), ((0, b"bar"),))
                        self.assertTrue(v == src and v is not src)
                        self.assertEqual(calls[-1], (n, 0, 11, 15, 11))
        self.assertEqual(len(calls), 4)

    @unittest.skipUnless(hasattr(blit._lib, "pinea_compose_ui"), "requires native layers")
    def test_real_abi_bounds_and_equivalence(self):
        data = self.pic
        overlay_pixels = (0, ((0, b"ABC"), (len(data) - 1, b"z")))
        bar = ((0, b"xyz"),)
        expected = compose_reference(data, self.head, overlay_pixels, bar)
        with patch.object(sb, "_over", side_effect=AssertionError("unwanted fallback")):
            self.assertTrue(blit.compose_ui(data, self.head, overlay_pixels, bar) == expected)
        for args in [
            (data, None, (len(data), ((1, b"xyz"),))),
            (data, None, (-1, ())),
            (data, None, None, ((0, b""),)),
            (data, b"too small"),
            (data[:123], None, None, bar),
        ]:
            self.assertRaises(ValueError, blit.compose_ui, *args)


if __name__ == "__main__":
    unittest.main()
