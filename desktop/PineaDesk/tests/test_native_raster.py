"""Synthetic comparison of the standalone C raster kernels and Pillow.

Run python -IB tests/test_native_raster.py. Add --bench for paired host timings.
Unit tests check both sides of the scanout with canaries. Benchmarks allocate
a fresh bytes object as in the production built-in. No sensors or live frames.
"""

import ctypes as C
from contextlib import contextmanager
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui as ui
import motion

SCREEN = 640 * 480 * 3
MASK = 192 * 144
DEFAULTS = dict(
    status="on",
    cloud=True,
    opened=True,
    message="",
    source="local",
    pose="idle",
    frame=0,
    skin=0,
    quota=5,
)
GUARD = b"X" * 32


class Probe:
    def __init__(self, lib):
        self.lib = lib
        self.out = C.create_string_buffer(GUARD + bytes(SCREEN) + GUARD)
        self.ptr = C.addressof(self.out) + len(GUARD)
        lib.test_panel29.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_char_p]
        lib.test_panel35.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p]
        lib.test_panel35.restype = None
        lib.test_panel36.argtypes = [C.c_void_p] + [C.c_char_p] * 5
        lib.test_panel36.restype = None
        lib.test_waiting29.argtypes = [C.c_void_p, C.c_char_p, C.c_double]
        lib.test_waiting29.restype = lib.test_panel29.restype = None

    def panel(self, base, preview, mask):
        assert (len(base), len(preview), len(mask)) == (SCREEN, MASK * 3, MASK)
        self.lib.test_panel29(self.ptr, base, preview, mask)
        return C.string_at(self.ptr, SCREEN)

    def waiting(self, base, seconds):
        assert len(base) == SCREEN
        self.lib.test_waiting29(self.ptr, base, seconds)
        return C.string_at(self.ptr, SCREEN)

    def call(self, base, preview, mask, pet):
        assert len(base) == SCREEN and len(preview) in (0, MASK * 3)
        assert len(mask) == MASK and len(pet) == 140 * 144 * 3
        self.lib.test_panel35(self.ptr, base, preview or None, mask, pet)
        return C.string_at(self.ptr, SCREEN)

    def caption(self, base, preview, mask, pet, text):
        assert len(base) == SCREEN and len(preview) in (0, MASK * 3)
        assert len(mask) == MASK and len(pet) == 140 * 144 * 3 and len(text) in (0, 640 * 101 * 3)
        self.lib.test_panel36(self.ptr, base, preview or None, mask, pet, text or None)
        return C.string_at(self.ptr, SCREEN)

    def check(self):
        if self.out[: len(GUARD)] != GUARD or self.out[-len(GUARD) - 1 : -1] != GUARD:
            raise AssertionError("scanout bounds")


@contextmanager
def native():
    windows = sys.platform == "win32"
    zig = ROOT / "native" / ".cross21" / "ziglang" / ("zig.exe" if windows else "zig")
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if zig.exists():
        cmd = [str(zig), "cc"]
    elif cc:
        cmd = [cc]
    else:
        raise unittest.SkipTest("native29 needs a C11 compiler")
    with tempfile.TemporaryDirectory(prefix="raster29-") as tmp:
        dll = Path(tmp) / ("raster.dll" if windows else "raster.so")
        # Zig/MinGW at -Os links a size-first memcpy even for a full frame.
        # The Linux production binary imports memcpy from libc.
        opt = "-O2" if windows else "-Os"
        subprocess.run(
            cmd
            + [
                opt,
                "-std=c11",
                "-shared",
                "-fPIC",
                "-fno-sanitize=all",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(ROOT / "tests" / "native_raster_probe.c"),
                "-lm",
                "-o",
                str(dll),
            ],
            cwd=tmp,
            check=True,
        )
        lib = C.CDLL(str(dll))
        try:
            yield Probe(lib)
        finally:
            if windows:
                import _ctypes

                _ctypes.FreeLibrary(lib._handle)


class NativeRasterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = cls.enterClassContext(native())

    def tearDown(self):
        ui._panel_surface.cache_clear()
        self.probe.check()

    def test_pulse_rgb_and_time_boundaries(self):
        rng = random.Random(29)
        seconds = [-1, 0, 1e-10, 0.1, 0.4, 0.8, 1.2, 2.4, 86400.01]
        seconds.extend(i / 333 for i in range(401))
        base = bytearray(rng.randbytes(SCREEN))
        off = (390 * 640 + 320) * 3
        for i, dt in enumerate(seconds):
            if i % 3 == 0:
                base[off : off + 3] = rng.randbytes(3)
            rgb = bytes(base)
            expected = motion.waiting_rgb(rgb, dt)
            self.assertTrue(self.probe.waiting(rgb, dt) == expected, dt)
            with patch.object(motion, "_waiting29", self.probe.waiting):
                self.assertTrue(motion.waiting_rgb(rgb, dt) == expected, dt)
        with patch.object(motion, "_waiting29", self.probe.waiting):
            with self.assertRaises(ValueError):
                motion.waiting_rgb(bytes(10), 1.2)
            self.assertIs(motion.waiting_rgb(rgb, 0), rgb)

    def test_two_tiles_with_and_without_camera(self):
        rng = random.Random(35)
        rgb = rng.randbytes(SCREEN)
        for tile in (b"", rng.randbytes(3 * MASK)):
            for mask in (rng.randbytes(MASK), ui._rounded(192, 144, 13).tobytes(), b"\xff" * MASK):
                pet = rng.randbytes(140 * 144 * 3)
                expected = Image.frombytes("RGB", (640, 480), rgb)
                if tile:
                    expected.paste(
                        Image.frombytes("RGB", (192, 144), tile),
                        (35, 91),
                        Image.frombytes("L", (192, 144), mask),
                    )
                expected.paste(Image.frombytes("RGB", (140, 144), pet), (237, 91))
                self.assertTrue(self.probe.call(rgb, tile, mask, pet) == expected.tobytes())
                self.probe.check()

    def test_caption_generation_and_clear_never_affect_other_rows(self):
        rng = random.Random(36)
        rgb, mask, pet = rng.randbytes(SCREEN), rng.randbytes(MASK), rng.randbytes(140 * 144 * 3)
        for preview in (b"", rng.randbytes(3 * MASK)):
            raw = self.probe.call(rgb, preview, mask, pet)
            for band in (b"", rng.randbytes(640 * 101 * 3), bytes(640 * 101 * 3), b""):
                expected = raw[: 259 * 1920] + band + raw[360 * 1920 :] if band else raw
                self.assertTrue(self.probe.caption(rgb, preview, mask, pet, band) == expected)
                self.probe.check()

    def test_panel_every_channel_and_custom_masks(self):
        rng = random.Random(129)
        rgb = rng.randbytes(SCREEN)
        tile = rng.randbytes(MASK * 3)
        masks = [
            bytes(MASK),
            bytes([255]) * MASK,
            rng.randbytes(MASK),
            bytes(range(256)) * (MASK // 256),
            ui._rounded(192, 144, 13).tobytes(),
        ]
        hole = bytearray(masks[1])
        hole[MASK // 2 + 7] = 0
        masks.append(bytes(hole))
        for i, mask in enumerate(masks):
            image = Image.frombytes("RGB", (640, 480), rgb)
            image.paste(
                Image.frombytes("RGB", ui._SIZE, tile),
                ui._PREVIEW_XY,
                Image.frombytes("L", ui._SIZE, mask),
            )
            self.assertTrue(self.probe.panel(rgb, tile, mask) == image.tobytes(), i)

    def test_live_panel_with_skin_changes_and_no_cached_sensor_frame(self):
        rng = random.Random(229)
        with patch.object(ui, "_panel29", self.probe.panel):
            for i, hand in enumerate((*ui._HANDS, *ui._GUIDE)):
                for skin in range(4):
                    opts = dict(
                        DEFAULTS, hand=hand, skin=skin, waves=i, preview=rng.randbytes(MASK * 3)
                    )
                    ref = ui.render(None, **opts).tobytes()
                    self.assertTrue(ui.render(None, packed=True, **opts) == ref, (hand, skin))
            ui._panel_surface.cache_clear()
            tile = rng.randbytes(3 * MASK)
            old = ui.render(None, preview=tile, packed=True, **DEFAULTS)
            static = ui._panel_surface("on", True, 0, 5, "", True, 0, False, True)
            self.assertIsInstance(static, ui._NativePanelRaster)
            self.assertNotIn(tile[:200], static.base)
            blank = ui.render(None, preview=bytes(len(tile)), packed=True, **DEFAULTS)
            self.assertNotEqual(old, blank)
            self.assertTrue(ui.render(None, preview=tile, packed=True, **DEFAULTS) == old)
            lost = ui.render(None, preview=None, **DEFAULTS).tobytes()
            for bad in (None, bytearray(tile), tile[1:], tile + b"!", b""):
                self.assertTrue(ui.render(None, preview=bad, packed=True, **DEFAULTS) == lost)


def bench():
    # The private buffer from PyBytes_FromStringAndSize(NULL, size) is filled
    # before any other consumer can see it. Avoid a second 921,600 byte copy.
    allocate = C.PYFUNCTYPE(C.py_object, C.c_void_p, C.c_ssize_t)(
        ("PyBytes_FromStringAndSize", C.pythonapi)
    )
    address = C.PYFUNCTYPE(C.c_void_p, C.py_object)(("PyBytes_AsString", C.pythonapi))

    def emit(fn, *args):
        out = allocate(None, SCREEN)
        fn(address(out), *args)
        return out

    rng = random.Random(329)
    img = Image.frombytes("RGB", (640, 480), rng.randbytes(SCREEN))
    rgb = img.tobytes()
    frames = [rng.randbytes(MASK * 3) for _ in range(8)]
    with native() as lib, patch.object(ui, "_panel29", lambda *a: emit(lib.lib.test_panel29, *a)):
        old = ui._PanelRaster(img)
        fast = ui._NativePanelRaster(img)
        for name, ref, alt in (
            ("panel", lambda i: old.frame(frames[i % 8]), lambda i: fast.frame(frames[i % 8])),
            (
                "waiting",
                lambda i: motion.waiting_rgb(rgb, 0.01 + i / 60),
                lambda i: emit(lib.lib.test_waiting29, rgb, 0.01 + i / 60),
            ),
        ):
            timings = [[], []]
            for j in (0, 1, 1, 0):
                fn = (ref, alt)[j]
                for i in range(8):
                    if ref(i) != alt(i):
                        raise ValueError("pixel mismatch")
                for i in range(96):
                    start = time.perf_counter_ns()
                    fn(i)
                    timings[j].append((time.perf_counter_ns() - start) / 1e6)
            for label, data in zip(("reference", "C probe"), timings):
                print(
                    name,
                    label,
                    "n",
                    len(data),
                    "median_ms",
                    round(statistics.median(data), 4),
                    "p95_ms",
                    round(sorted(data)[int(len(data) * 0.95)], 4),
                )
        lib.check()


if __name__ == "__main__":
    if sys.argv[1:] == ["--bench"]:
        bench()
    else:
        unittest.main()
