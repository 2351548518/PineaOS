"""Only synthetic, in-memory frames. No board hardware or app services needed."""

import ctypes as C
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "native"), str(ROOT / "app")]
import motion
import native_blit as blit


def pattern():
    # Many spatial edges, including 0 bytes, to catch off-by-one sampling.
    source = bytes(range(256)) * (640 * 480 * 3 // 256)
    return Image.frombytes("RGB", (640, 480), source), Image.frombytes(
        "RGB", (640, 480), source[::-1]
    )


class TestBlitBridge(unittest.TestCase):
    def test_checked_in_binary_when_present(self):
        if not blit._BOARD_LIB.is_file():
            self.skipTest("Build using python native/build.py to check the board binary")
        data = blit._BOARD_LIB.read_bytes()
        self.assertEqual(data[:6], b"\x7fELF\x02\x01")
        self.assertEqual(data[16:20], b"\x03\x00\xb7\x00")
        for symbol in (
            b"pinea_blit_version",
            b"pinea_returning",
            b"pinea_paging",
            b"pinea_rgb_to_bgr",
            b"pinea_opening",
            b"pinea_paging_header",
            b"pinea_rgba_to_rgb",
            b"pinea_paging_layers",
        ):
            self.assertIn(symbol + b"\0", data)
        self.assertNotIn(b"rust_eh_personality\0", data)

    def test_invalid_input(self):
        for value in (
            None,
            b"",
            bytes(640 * 480 * 4),
            Image.new("RGB", (1, 1)),
            Image.new("RGBA", (640, 480)),
            Image.new("L", (640, 480)),
        ):
            with self.assertRaises(ValueError):
                blit._rgb(value)
            with self.assertRaises(ValueError):
                blit.rgb_to_bgr(value)
        for prepare in (blit.prepare_returning, blit.prepare_paging):
            with self.assertRaises(ValueError):
                prepare(None, None, 1, output="BGRA")
        for header in (
            b"",
            bytes(640 * 121 * 3),
            bytes(640 * 123 * 3),
            bytearray(640 * 122 * 3),
            Image.new("RGB", (640, 122)),
        ):
            with self.assertRaisesRegex(ValueError, "640x122"):
                blit.prepare_paging(None, None, 1, header=header)

    def test_paging_header_with_both_bridge_versions(self):
        first, second = pattern()
        header = Image.new("RGB", (640, 122), (255, 0, 36))
        raw = header.tobytes()
        pixels = len(raw)
        for output in ("RGB", "BGR"):
            fixed = header.tobytes("raw", output)
            for current in (True, False):
                calls = []

                def render(old, new, out, size, shift, next_page, chrome, alpha, *extra):
                    calls.append(shift)
                    if current:
                        self.assertEqual(extra, (fixed, pixels))
                        self.assertNotEqual(old[:pixels], fixed)
                    else:
                        self.assertFalse(extra)
                        self.assertEqual(old[:pixels], fixed)
                        self.assertEqual(new[:pixels], fixed)
                    C.memmove(out, new if chrome else old, size)
                    if current:
                        C.memmove(out, fixed, pixels)
                    return 0

                class Bridge:
                    pinea_paging = staticmethod(render)

                if current:
                    Bridge.pinea_paging_header = staticmethod(render)
                with (
                    self.subTest(output=output, current=current),
                    patch.object(blit, "_lib", Bridge),
                ):
                    draw = blit.prepare_paging(first, second, 1, output=output, header=raw)
                    for p in (-1, 0.3, 0.8, 1):
                        src = first if p < 0.5 else second
                        self.assertEqual(draw(p), fixed + src.tobytes("raw", output)[pixels:])
                    self.assertEqual(calls, [0, 138, 573, 640] if current else [138, 573])

    def test_rgba_input_bridge_and_fallback(self):
        rgba = bytes([99, 34, 255, 0, 0, 1, 252, 255]) * (640 * 480 // 2)
        rgb = bytes([99, 34, 255, 0, 1, 252]) * (640 * 480 // 2)
        for invalid in (None, b"", rgba[:-1], rgba + b"x", bytearray(rgba), memoryview(rgba), rgb):
            with self.assertRaises(ValueError):
                blit.rgba_to_rgb(invalid)
        with patch.object(blit, "_lib", None):
            self.assertEqual(blit.rgba_to_rgb(rgba), rgb)
        with patch.object(blit, "_lib") as kernel:

            def write(src, out, size, length):
                self.assertIs(src, rgba)
                self.assertEqual((size, length), (len(rgb), len(rgba)))
                C.memmove(out, rgb, size)
                return 0

            kernel.pinea_rgba_to_rgb.side_effect = write
            result = blit.rgba_to_rgb(rgba)
            self.assertIsInstance(result, bytes)
            self.assertEqual(result, rgb)
            kernel.pinea_rgba_to_rgb.assert_called_once()

    def test_fixed_wallpaper_requires_complete_immutable_planes_and_matching_kernel(self):
        grid = bytes(640 * 265 * 4)
        wall = bytes(640 * 265 * 3)
        for value in (
            (),
            (grid, grid),
            (grid, grid, wall, wall),
            (grid, wall, grid),
            (grid[:-1], grid, wall),
            (grid, grid + b"x", wall),
            (grid, grid, wall[:-1]),
            (bytearray(grid), grid, wall),
            (grid, grid, memoryview(wall)),
        ):
            with self.assertRaisesRegex(ValueError, "640x265"):
                blit.prepare_paging(None, None, 1, layers=value)
        with patch.object(blit, "_lib", object()), patch.object(blit, "load_error", ""):
            with self.assertRaisesRegex(RuntimeError, "wallpaper"):
                blit.prepare_paging(None, None, 1, layers=(grid, grid, wall))

    def test_layer_bridge_pins_inputs_without_copy_and_preserves_order(self):
        first, second = pattern()
        raw = first.tobytes(), second.tobytes()
        layers = (
            bytes([1, 0, 255, 130]) * (640 * 265),
            bytes([48, 64, 31, 19]) * (640 * 265),
            bytes([0, 42, 33]) * (640 * 265),
        )
        header = bytes([255, 0, 0]) * (640 * 122)

        def capture(old, new, out, size, *args):
            C.memmove(out, old, size)
            return 0

        with patch.object(blit, "_lib") as kernel:
            kernel.pinea_paging_layers.side_effect = capture
            draw = blit.prepare_paging(*raw, -1, layers=layers)
            self.assertIs(draw(0), raw[0])
            self.assertIs(draw(1), raw[1])
            kernel.pinea_paging_layers.assert_not_called()
            self.assertEqual(draw(0.5), raw[0])
            args = kernel.pinea_paging_layers.call_args.args
            self.assertEqual(args[4:10], (320, False, True, 0.5, None, 0))
            for index, data in zip((0, 1, 10, 11, 13), (*raw, *layers)):
                self.assertIs(args[index], data)
            self.assertEqual((args[12], args[14]), (len(layers[0]), len(layers[2])))
            draw = blit.prepare_paging(first, second, 1, output="BGR", header=header, layers=layers)
            draw(0.5)
            args = kernel.pinea_paging_layers.call_args.args
            self.assertEqual(args[8][:3], b"\0\0\xff")
            self.assertEqual(args[9], len(header))
            self.assertEqual(args[10][:4], bytes([255, 0, 1, 130]))
            self.assertEqual(args[11][:4], bytes([31, 64, 48, 19]))
            self.assertEqual(args[13][:3], bytes([33, 42, 0]))
            kernel.pinea_paging.assert_not_called()
            kernel.pinea_paging_header.assert_not_called()

    def test_bgr_packing_without_native_code(self):
        first, _ = pattern()
        rgb = first.tobytes()
        expected = bytearray(rgb)
        expected[::3], expected[2::3] = rgb[2::3], rgb[::3]
        with patch.object(blit, "_lib", None):
            self.assertEqual(blit.rgb_to_bgr(first), expected)
            self.assertEqual(blit.rgb_to_bgr(rgb), expected)
            self.assertEqual(blit.rgb_to_bgr(bytes(expected)), rgb)

    def test_new_output_is_owned_and_only_published_on_success(self):
        def fill(ptr, size, value):
            C.memset(ptr, value, size)
            return 0

        for api in (blit._BYTES_API, None):
            with patch.object(blit, "_BYTES_API", api):
                scratch = blit._scratch()
                if api is not None:
                    self.assertIsNone(scratch)
                first = blit._emit(scratch, fill, (), (79,))
                self.assertIsInstance(first, bytes)
                for i in range(12):
                    later = blit._emit(scratch, fill, (), (i,))
                    self.assertEqual(later, bytes([i]) * blit._BYTES)
                self.assertEqual(first, b"O" * blit._BYTES)
                with self.assertRaises(ValueError):
                    blit._emit(scratch, lambda *args: -1, (), ())
                with self.assertRaises(ArithmeticError):
                    blit._emit(scratch, lambda *args: 1 / 0, (), ())

    def test_prepares_bgr_once_and_preserves_endpoints(self):
        first, second = pattern()
        with (
            patch.object(blit, "_lib") as kernel,
            patch.object(blit, "rgb_to_bgr", wraps=blit.rgb_to_bgr) as convert,
        ):

            def render(a, b, out, size, *args):
                C.memmove(out, b, size)
                return 0

            kernel.pinea_paging.side_effect = kernel.pinea_returning.side_effect = render
            for prepare, pt in ((blit.prepare_paging, 1), (blit.prepare_returning, None)):
                convert.reset_mock()
                draw = prepare(first, second, pt, output="BGR")
                self.assertEqual(draw(0), first.tobytes("raw", "BGR"))
                for p in (0.1, 0.47, 0.8, 1):
                    self.assertEqual(draw(p), second.tobytes("raw", "BGR"))
                self.assertEqual(convert.call_count, 2)

    def test_unavailable(self):
        with patch.object(blit, "_lib", None):
            self.assertFalse(blit.available())
            with self.assertRaises(RuntimeError):
                blit.prepare_paging(None, None, 1)
            with self.assertRaises(RuntimeError):
                blit.prepare_opening(None, None, None)

    def test_opening_geometry_and_endpoints(self):
        first, second = pattern()
        self.assertEqual(C.sizeof(blit._Opening), 56)
        with patch.object(blit, "_lib") as kernel, patch.object(blit, "_BYTES_API", None):
            kernel.pinea_opening.return_value = 0
            draw = blit.prepare_opening(first, second.tobytes(), (-20, 700))
            self.assertEqual(draw(0), first.tobytes())
            self.assertEqual(draw(1.1), second.tobytes())
            kernel.pinea_opening.assert_not_called()
            draw(0.95)
            g = C.cast(kernel.pinea_opening.call_args.args[-1], C.POINTER(blit._Opening)).contents
            self.assertEqual((g.x, g.y, g.cx, g.cy), (0, 479, 320, 209))
            self.assertEqual((g.hw, g.hh, g.flags, g.tint), (300, 139, 3, 1.0))
            blit.prepare_opening(first, second)(0.001)
            g = C.cast(kernel.pinea_opening.call_args.args[-1], C.POINTER(blit._Opening)).contents
            self.assertEqual((g.x, g.y, g.flags, g.tint), (320, 240, 0, 0.0))

    def test_corner_table_is_exact(self):
        self.assertEqual(blit._insets(0), bytes(32))
        self.assertEqual(blit._insets(1), bytes(32))
        for radius in range(2, 33):
            side = radius * 2
            mask = Image.new("L", (side, side))
            ImageDraw.Draw(mask).ellipse((0, 0, side - 1, side - 1), fill=255)
            table = blit._insets(radius)
            self.assertEqual(len(table), 32)
            rows = []
            for cut in table[:radius]:
                rows.append(bytes(cut) + b"\xff" * (side - 2 * cut) + bytes(cut))
            self.assertEqual(b"".join(rows + rows[::-1]), mask.tobytes())

    def test_prepare_clamps_origin_and_preserves_snapshots(self):
        first, second = pattern()
        with patch.object(blit, "_lib") as kernel, patch.object(blit, "_BYTES_API", None):
            kernel.pinea_returning.return_value = 0
            draw = blit.prepare_returning(first, second.tobytes(), (-200, 999))
            before = first.tobytes()
            first.paste("black", (0, 0, 640, 480))
            self.assertEqual(draw(-1), before)
            self.assertEqual(draw(1), second.tobytes())
            kernel.pinea_returning.assert_not_called()
            draw(0.5)
            args = kernel.pinea_returning.call_args.args
            self.assertEqual(args[3], 640 * 480 * 3)
            left, top, width, height, corners = args[4:9]
            self.assertEqual((left, top + height), (0, 480))
            self.assertEqual(height, round(width * 0.75))
            self.assertEqual(len(corners), 32)
            kernel.pinea_paging.return_value = -1
            with self.assertRaises(ValueError):
                blit.prepare_paging(first, second, 1)(0.5)


@unittest.skipUnless(blit.available(), "Requires Linux/AArch64 or native/build.py --host")
class TestNativeKernels(unittest.TestCase):
    def setUp(self):
        self.first, self.second = pattern()

    def check_frame(self, actual, expected):
        self.assertIsInstance(actual, bytes)
        self.assertEqual(len(actual), 640 * 480 * 3)
        if actual != expected.tobytes():
            # A floating-point blend may differ by one level on some builds.
            img = Image.frombytes("RGB", (640, 480), actual)
            diff = ImageChops.difference(img, expected)
            self.assertLessEqual(max(high for _, high in diff.getextrema()), 1, diff.getbbox())

    def test_native_returning(self):
        for center in (None, (-10, 900), (580, 162), (102, 310)):
            draw = blit.prepare_returning(self.first.tobytes(), self.second, center)
            for p in (-0.01, 0, 0.003, 0.1, 0.21, 0.34, 0.45, 0.5, 0.74, 0.86, 0.999, 1.2):
                with self.subTest(center=center, p=p):
                    self.check_frame(draw(p), motion.returning(self.first, self.second, center, p))

    def test_native_opening(self):
        for center in (None, (0, 0), (639, 479), (-100, 890), (87, 168), (521, 353)):
            draw = blit.prepare_opening(self.first, self.second.tobytes(), center)
            for p in (
                -0.01,
                0,
                0.001,
                0.03,
                0.1,
                0.25,
                0.4,
                0.43,
                0.5,
                0.62,
                0.72,
                0.86,
                0.87,
                0.89,
                0.97,
                1,
                1.1,
            ):
                with self.subTest(center=center, p=p):
                    self.check_frame(draw(p), motion.opening(self.first, self.second, center, p))
        before = self.first.tobytes()
        draw = blit.prepare_opening(self.first, self.second)
        self.first.paste("white", (0, 0, 640, 480))
        self.assertEqual(draw(0), before)

    def test_native_paging(self):
        for direction in (1, -1):
            draw = blit.prepare_paging(self.first, self.second, direction)
            for p in (0, 0.001, 0.1, 0.27, 0.499999999, 0.5, 0.76, 0.999, 1):
                with self.subTest(direction=direction, p=p):
                    self.check_frame(draw(p), motion.paging(self.first, self.second, direction, p))

    def test_fixed_header_and_sparse_dock(self):
        header = Image.new("RGB", (640, 122), (42, 239, 0))
        ImageDraw.Draw(header).ellipse((249, 7, 347, 105), fill="orange")
        first = self.first.tobytes()
        second = bytearray(first)
        second[: 387 * 1920] = self.second.tobytes()[: 387 * 1920]
        for offset in (
            397 * 1920,
            397 * 1920 + 127,
            397 * 1920 + 128,
            426 * 1920 + 906,
            474 * 1920 - 1,
        ):
            second[offset] ^= 255
        second = bytes(second)
        page = Image.frombytes("RGB", (640, 480), second)
        for direction in (1, -1):
            for output in ("RGB", "BGR"):
                draw = blit.prepare_paging(
                    first, second, direction, output=output, header=header.tobytes()
                )
                for p in (-0.1, 0, 0.12, 0.490, 0.5, 0.572, 0.95, 1, 1.1):
                    expected = motion.paging(self.first, page, direction, p)
                    expected.paste(header)
                    raw = draw(p)
                    self.assertEqual(raw[: 640 * 122 * 3], header.tobytes("raw", output))
                    if output == "BGR":
                        raw = blit.rgb_to_bgr(raw)
                    self.check_frame(raw, expected)

    def test_native_rgba_to_rgb(self):
        kernel = blit._lib.pinea_rgba_to_rgb
        rgb = self.first.tobytes()
        img = self.first.convert("RGBA")
        img.putalpha(Image.frombytes("L", (640, 480), bytes(range(256)) * 1200))
        src = img.tobytes()
        converted = blit.rgba_to_rgb(src)
        self.assertEqual(converted, img.convert("RGB").tobytes())
        self.assertEqual(converted, rgb)
        self.assertEqual(
            blit.rgba_to_rgb(src[::-1]),
            Image.frombytes("RGBA", (640, 480), src[::-1]).convert("RGB").tobytes(),
        )
        out = C.create_string_buffer(len(src) + len(rgb))
        # At offset len(rgb) the output would still overlap the RGBA tail.
        tail = C.cast(C.byref(out, len(rgb)), C.POINTER(C.c_char))
        for args in (
            (None, out, len(rgb), len(src)),
            (src, None, len(rgb), len(src)),
            (src, out, len(rgb) - 1, len(src)),
            (src, out, len(rgb), len(src) - 1),
            (out, out, len(rgb), len(src)),
            (out, tail, len(rgb), len(src)),
        ):
            self.assertEqual(kernel(*args), -1)
        self.assertEqual(out.raw, bytes(len(out)))

    def test_fixed_wallpaper_native_matches_pillow(self):
        # Include every alpha, nonblack fully transparent pixels, opaque spans,
        # seams on both sides of 16px vectors and markers at the grid edges.
        size = (640, 265)
        header = bytes([237, 34, 21]) * (640 * 122)
        wall = self.first.crop((0, 122, 640, 387))
        grids = []
        for i, src in enumerate((self.first, self.second)):
            grid = src.crop((0, 10 + i, 640, 275 + i)).convert("RGBA")
            mask = Image.new("L", size)
            mask.paste(Image.frombytes("L", (640, 64), bytes(range(256)) * 160), (0, 10))
            ImageDraw.Draw(mask).rounded_rectangle((15, 101, 213, 215), radius=25, fill=255)
            mask.putpixel((0, 0), 137)
            mask.putpixel((639, 264), 255)
            grid.putalpha(mask)
            grids.append(grid)
        layers = (grids[0].tobytes(), grids[1].tobytes(), wall.tobytes())
        for direction in (1, -1):
            for order in ("RGB", "BGR"):
                draw = blit.prepare_paging(
                    self.first, self.second, direction, header=header, output=order, layers=layers
                )
                for p in (0, 0.001, 0.023, 0.091, 0.094, 0.096, 0.288, 0.5, 0.7, 0.923, 0.999, 1):
                    t = blit._smooth(p)
                    offset = round(640 * t)
                    expected = motion.paging(self.first, self.second, direction, p)
                    expected.paste(Image.frombytes("RGB", (640, 122), header))
                    if 0 < p < 1:
                        fixed = wall.copy()
                        fixed.paste(grids[0], (-direction * offset, 0), grids[0])
                        fixed.paste(grids[1], (direction * (640 - offset), 0), grids[1])
                        expected.paste(fixed, (0, 122))
                    result = draw(p)
                    if order == "BGR":
                        result = blit.rgb_to_bgr(result)
                    self.assertTrue(
                        result[122 * 1920 : 387 * 1920]
                        == expected.crop((0, 122, 640, 387)).tobytes(),
                        (direction, order, p, offset),
                    )
                    self.check_frame(result, expected)

    def test_fixed_wallpaper_rejects_bad_or_aliased_planes(self):
        kernel = blit._lib.pinea_paging_layers
        a = self.first.tobytes()
        b = self.second.tobytes()
        out = C.create_string_buffer(blit._BYTES)
        cut = C.cast(C.byref(out, len(a) - 1), C.c_char_p)
        args = [
            a,
            b,
            out,
            len(a),
            34,
            1,
            0,
            0.1,
            a,
            640 * 122 * 3,
            a,
            b,
            640 * 265 * 4,
            a,
            640 * 265 * 3,
        ]
        for index, values in (
            (2, [None]),
            (3, [0]),
            (4, [641]),
            (7, [float("nan")]),
            (8, [None, out, cut]),
            (9, [0, 640 * 122 * 3 - 1]),
            (10, [None, out, cut]),
            (11, [None, out, cut]),
            (12, [0, 640 * 265 * 4 + 1]),
            (13, [None, out, cut]),
            (14, [0, 640 * 265 * 3 - 1]),
        ):
            for value in values:
                bad = args.copy()
                bad[index] = value
                self.assertEqual(kernel(*bad), -1, index)
        self.assertEqual(out.raw, bytes(len(a)))
        args[8:10] = [None, 0]
        self.assertEqual(kernel(*args), 0)
        self.assertEqual(out.raw[: 640 * 122 * 3], a[: 640 * 122 * 3])

    def test_native_bgr_conversion_and_order(self):
        rgb = self.first.tobytes()
        expected = self.first.tobytes("raw", "BGR")
        self.assertTrue(hasattr(blit._lib, "pinea_rgb_to_bgr"))
        self.assertEqual(blit.rgb_to_bgr(rgb), expected)
        self.assertEqual(blit.rgb_to_bgr(expected), rgb)
        for prepare, point in (
            (blit.prepare_returning, (3, 477)),
            (blit.prepare_paging, -1),
            (blit.prepare_paging, 1),
        ):
            rgb_frame = prepare(rgb, self.second, point)
            bgr_frame = prepare(rgb, self.second, point, output="BGR")
            for progress in (-0.1, 0.15, 0.45, 0.5, 0.725, 0.989, 1, 1.2):
                ref = Image.frombytes("RGB", (640, 480), rgb_frame(progress))
                self.assertEqual(bgr_frame(progress), ref.tobytes("raw", "BGR"))

    def test_snapshot_and_public_interface(self):
        draw = blit.prepare_paging(self.first, self.second, 1)
        previous = draw(0.4)
        draw(0.8)
        self.check_frame(previous, motion.paging(self.first, self.second, 1, 0.4))
        for bridge, reference, pos in (
            (blit.returning, motion.returning, None),
            (blit.paging, motion.paging, -1),
        ):
            image = bridge(self.first, self.second, pos, 0.37)
            self.assertEqual((image.mode, image.size), ("RGB", (640, 480)))
            self.check_frame(image.tobytes(), reference(self.first, self.second, pos, 0.37))

    def test_native_parameter_validation(self):
        a = self.first.tobytes()
        b = self.second.tobytes()
        out = C.create_string_buffer(blit._BYTES)
        self.assertEqual(blit._lib.pinea_opening(a, b, out, len(a), None), -1)
        bad = blit._Opening(10, 80, 40, 99, 91, 70, 99, 83, 0, 1, 0.25, 0.2, 0.2)
        self.assertEqual(blit._lib.pinea_opening(a, b, out, len(a), C.byref(bad)), -1)
        self.assertEqual(blit._lib.pinea_rgb_to_bgr(a, out, len(a) - 1), -1)
        self.assertEqual(blit._lib.pinea_rgb_to_bgr(None, out, len(a)), -1)
        self.assertEqual(blit._lib.pinea_rgb_to_bgr(out, out, len(a)), -1)
        for invalid in ((641, 0, 80, 60), (580, 0, 80, 60), (0, 0, 0, 480), (0, 0, 640, -1)):
            self.assertEqual(
                blit._lib.pinea_returning(a, b, out, len(a), *invalid, bytes(32), 0.3), -1
            )
        self.assertEqual(blit._lib.pinea_paging(a, b, out, 8, 5, 1, 0, 0.9), -1)
        self.assertEqual(blit._lib.pinea_paging(a, b, out, len(a), 641, 1, 0, 0.9), -1)
        self.assertEqual(blit._lib.pinea_paging(a, b, out, len(a), 120, 1, 0, float("nan")), -1)
        self.assertEqual(blit._lib.pinea_paging(None, b, out, len(a), 120, 1, 0, 0.1), -1)
        self.assertEqual(blit._lib.pinea_paging(out, b, out, len(a), 120, 1, 0, 0.1), -1)
        kernel = blit._lib.pinea_paging_header
        n = 640 * 122 * 3
        for ptr, size in (
            (None, n),
            (a, n - 1),
            (a, n + 1),
            (out, n),
            (C.cast(C.byref(out, 8192), C.c_char_p), n),
        ):
            self.assertEqual(kernel(a, b, out, len(a), 120, 1, 0, 0.1, ptr, size), -1)
        self.assertEqual(out.raw, bytes(len(a)))


if __name__ == "__main__":
    unittest.main()
