"""On-board synthetic panel benchmark. No display, ALSA, touch or sensor I/O."""

from datetime import datetime
from pathlib import Path
from statistics import median
from types import SimpleNamespace
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "qa42"
sys.path[:0] = [str(QA / "app"), str(QA / "native")]
import desktop_ui
import quick_panel
import shade


class VirtualDevice:
    def __init__(self, value):
        self.value = value

    def write(self, value):
        self.value = int(value)
        return self.value

    def read(self):
        return self.value

    get_backlight = read
    set_backlight = write


def report(name, samples):
    # Nearest rank p95. Include all requested redraws, even scheduler outliers.
    p95 = sorted(samples)[(95 * len(samples) + 99) // 100 - 1]
    print(
        f"{name} n={len(samples)} median_ms={median(samples) / 1e6:.3f} "
        f"p95_ms={p95 / 1e6:.3f} max_ms={max(samples) / 1e6:.3f}"
    )


def main():
    ui = desktop_ui.Desktop()
    ui.clock = lambda: datetime(2026, 12, 19, 10, 18)
    ui.link_status = (99, False, 4)
    apps = [dict(id="minicpm_go", name="MiniCPM Go")]
    host = SimpleNamespace(
        ui=ui,
        apps=apps,
        screen=VirtualDevice(68),
        buddy=None,
        stats=lambda: dict(available=253, ghz=1.2, celsius=52, hz=59.3),
        period=0.0,
        show_panel=lambda pixels: None,
    )
    # Replace the lazy speaker handle before draw(), so no card is opened.
    sheet = shade.Sheet(host, lambda _: None, SimpleNamespace(state=[0] * 13))
    sheet.speaker = VirtualDevice(42)
    print("PineaDesk 640x480 RGB888, synthetic metrics, font", desktop_ui.FONT)
    print(
        "Warm Python Sheet.adjust + render_plan + full RGB assembly. Synthetic"
        " touch positions, in-memory controls, no rate limiter or scanout."
    )
    results = []
    for key, lo, y, source in (("brightness", 10, 103, None), ("volume", 0, 182, apps[0])):
        sheet.bind(source)
        host.screen.write(68)
        sheet.speaker.write(0 if source else 42)
        for _ in quick_panel.idle_steps(ui, apps, sheet.source, assemble=False):
            pass
        sheet.draw()
        assert sheet.hit(54, 182) == "@mute"
        assert sheet.metrics["volume"] == (0 if source else 42)
        Image.frombytes("RGB", (640, 480), sheet.pixels).save(
            QA / ("app.png" if source else "home.png")
        )
        if source:
            sheet.toggle_volume()
            assert sheet.metrics[key] == 42
        # A short warm-up is excluded. No image saving, assertions or coordinate
        # generation is timed. Reject samples that did not produce new artwork.
        for x in (276, 389, 450):
            sheet.adjust(key, x)
        samples = []
        first, last = quick_panel.RAIL_LEFT, quick_panel.RAIL_RIGHT
        for n in range(75):
            x = first + round((last - first) * n / 74)
            assert sheet.hit(x, y) == "@" + key
            previous = sheet.pixels
            start = time.perf_counter_ns()
            sheet.adjust(key, x)
            samples.append(time.perf_counter_ns() - start)
            value = round(lo + (100 - lo) * (x - first) / (last - first))
            assert sheet.metrics[key] == value and previous is not sheet.pixels
            centre = first + round((last - first) * (value - lo) / (100 - lo))
            index = (640 * y + centre) * 3
            assert sheet.pixels[index : index + 3] == b"\x13\x2f\x3b"
        sheet.adjust(key, last, True)
        assert sheet.metrics[key] == 100 and "drag" not in sheet.metrics
        report(key, samples)
        results.extend(samples)
    report("both", results)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:]:
        raise SystemExit(2)
    main()
