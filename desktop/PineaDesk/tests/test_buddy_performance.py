"""Synthetic RGB only. Run with --bench for paired timing and allocations."""

from pathlib import Path
from types import SimpleNamespace
import random
import statistics
import sys
import tempfile
import time
import tracemalloc
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from buddy import Buddy
import buddy_ui as ui


SIZE = 192 * 144 * 3
SCREEN = 640 * 480 * 3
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


def panel(rgb, packed, **opts):
    out = ui.render(None, **(dict(DEFAULTS, preview=rgb, packed=packed) | opts))
    return out if packed else out.tobytes()


class PanelRasterTest(unittest.TestCase):
    def tearDown(self):
        ui._panel_surface.cache_clear()

    def test_match_pillow_including_antialiased_corners_and_hand_changes(self):
        rng = random.Random(28)
        for skin in range(4):
            for hand in (*ui._GUIDE, *ui._HANDS):
                rgb = rng.randbytes(SIZE)
                opts = dict(
                    skin=skin,
                    cloud=bool(skin % 2),
                    quota=skin,
                    hand=hand,
                    waves=13,
                    skin_error=skin == 3,
                )
                with self.subTest(skin=skin, hand=hand):
                    self.assertEqual(panel(rgb, True, **opts), panel(rgb, False, **opts))

    def test_one_template_and_no_live_pixels_in_artwork(self):
        ui._panel_surface.cache_clear()
        first = bytes([16, 230, 189]) * (SIZE // 3)
        reference = panel(first, True)
        for i in range(6):
            frame = panel(bytes([i]) * SIZE, True)
            self.assertIs(type(frame), bytes)
            self.assertEqual(len(frame), SCREEN)
            self.assertNotEqual(frame, reference)
        self.assertEqual(panel(first, True), reference)
        self.assertEqual(ui._panel_surface.cache_info().misses, 1)
        template = ui._panel_surface("on", True, 0, 5, "", True, 0, False, True)
        self.assertNotIn(first[:300], template.back.tobytes())
        self.assertNotIn(first[:300], template.gaps[0].obj)
        self.assertNotEqual(panel(None, True), reference)

    def test_stale_frame_invalid_content_and_closed_panel(self):
        rgb = random.Random(82).randbytes(SIZE)
        for state in (*ui._STATES, "unknown"):
            if state == "on":
                continue
            self.assertEqual(panel(rgb, True, status=state), panel(None, False, status=state))
        blank = panel(None, False)
        for invalid in (bytearray(rgb), rgb[1:], rgb + b"!", b""):
            self.assertEqual(panel(invalid, True), blank)
        for h in (122, 480):
            base = Image.new("RGB", (640, h))
            opts = dict(DEFAULTS, opened=False)
            self.assertEqual(
                ui.render(base, **opts, preview=rgb, packed=True), ui.render(base, **opts).tobytes()
            )
            self.assertEqual(ui._panel_surface.cache_info().currsize, 0)

    def test_dispatch_coalesces_frames_and_expires_stale_thumbnail(self):
        t = [10.0]
        with tempfile.TemporaryDirectory() as tmp:
            b = Buddy(Path(tmp), clock=lambda: t[0])
            b.opened = b.previewing = True
            b.mode = "local"
            b.status = "on"
            b.sensor = SimpleNamespace(preview_id=1, preview=None)
            blank = b.picture(None, packed=True)
            b.sensor.preview = bytes([191, 35, 244]) * (SIZE // 3)
            b.sensor.preview_id += 1
            raw = b.picture(None, packed=True)
            self.assertNotEqual(raw, blank)
            self.assertNotIn(b.sensor.preview, b.last_frame)
            self.assertIsNone(b.picture(None, packed=True))
            self.assertEqual(b.picture(None).tobytes(), raw)
            self.assertEqual(b.picture(None, packed=True), raw)
            t[0] += 1.6
            self.assertEqual(b.picture(None, packed=True), blank)


def bench():
    """Same input and cache warmup in both paths. No device or file access."""
    rng = random.Random(28)
    frames = tuple(rng.randbytes(SIZE) for _ in range(8))
    for rgb in frames:
        if panel(rgb, True) != panel(rgb, False):
            raise ValueError("pixel mismatch")
    for packed in (False, True, True, False):
        panel(frames[0], packed)
        samples = []
        cpu = time.thread_time_ns()
        for _ in range(8):
            for rgb in frames:
                start = time.perf_counter_ns()
                panel(rgb, packed)
                samples.append((time.perf_counter_ns() - start) / 1e6)
        cpu_ms = (time.thread_time_ns() - cpu) / 1e6 / len(samples)
        tracemalloc.start()
        try:
            panel(frames[0], packed)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        print(
            "packed",
            packed,
            "frames",
            len(samples),
            "median_ms",
            round(statistics.median(samples), 3),
            "p95_ms",
            round(sorted(samples)[60], 3),
            "mean_cpu_ms",
            round(cpu_ms, 3),
            "python_peak_bytes",
            peak,
            flush=True,
        )
    ui._panel_surface.cache_clear()


if __name__ == "__main__":
    if sys.argv[1:] == ["--bench"]:
        bench()
    else:
        unittest.main()
