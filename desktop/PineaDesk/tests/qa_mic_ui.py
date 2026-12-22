"""Render synthetic call states. No microphones, camera, network or real frames."""

from pathlib import Path
from statistics import median
import sys
import time
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "qa44" if (ROOT / "qa44/app").is_dir() else ROOT
sys.path[:0] = [str(QA / "app"), str(QA / "native")]
import buddy_ui as ui


def cup():
    pic = Image.new("RGB", (576, 432), "#FDEAC6")
    d = ImageDraw.Draw(pic)
    d.rectangle((0, 0, 575, 236), "#CDE4DC")
    d.rounded_rectangle((23, -61, 274, 173), 12, "#ABDADA", outline="#FCFAF0", width=13)
    d.line((149, 0, 149, 169), "#FCFAF0", 13)
    d.line((32, 66, 267, 66), "#FCFAF0", 13)
    d.ellipse((331, 245, 526, 283), "#E5BC8B")
    for x, y, r in ((345, 124, 39), (423, 65, 44), (472, 127, 33), (376, 43, 40), (340, 79, 41)):
        d.line((407, 195, x, y), "#40634A", 6)
        d.ellipse((x - r, y - r * 0.6, x + r, y + r * 0.6), "#579869" if x > 400 else "#70B58D")
    d.rounded_rectangle((355, 161, 475, 254), 19, "#CA6846")
    d.rounded_rectangle((339, 151, 493, 176), 12, "#E68E65")
    d.ellipse((70, 314, 392, 379), "#E5B185")
    d.rounded_rectangle((243, 214, 337, 309), 36, None, outline="#C85F51", width=24)
    d.rounded_rectangle((98, 179, 279, 348), 36, "#E87A6C")
    d.ellipse((100, 133, 278, 208), "#834234", "#FFE6D1", 10)
    for x in (159, 220):
        d.ellipse((x - 8, 259, x + 8, 275), "#39251F")
    d.arc((173, 263, 206, 282), 5, 175, "#39251F", 6)
    return pic.resize((192, 144), Image.Resampling.LANCZOS).tobytes()


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    rgb = cup()
    phrase = "你看，红杯子在冲咱们笑呢！它是不是也听懂了刚才的笑话？"
    cases = (
        ("live", "speaking", (72, 7), "talk", phrase),
        ("quiet", "listening", (0, 2), "idle", ""),
        ("cut", "interrupted_auto", (85, 7), "surprise", ""),
        ("lag", "listening", (62, 11), "tilt", ""),
        ("stale", "listening", (-1, 0), "tilt", ""),
    )
    for key, state, mic, pose, text in cases:
        args = (4, "live", "", state, {}, False, "", rgb)
        opts = dict(remaining=179, pose=pose, frame=2, caption=text, mic=mic)
        pic = ui.detail(*args, **opts)
        packed = ui.detail(*args, packed=True, **opts)
        assert packed == pic.tobytes()
        pic.save(out / f"mic-{key}.png")
    runs = []
    for i in range(110):
        start = time.perf_counter_ns()
        ui._mic_tile(i % 22, 7)
        if i >= 22:
            runs.append((time.perf_counter_ns() - start) / 1000000)
    print("PASS synthetic image and packed paths match for", len(cases), "states")
    print(
        "Warm 210x102 indicator only, n",
        len(runs),
        "median ms",
        round(median(runs), 3),
        "p95 ms",
        round(sorted(runs)[83], 3),
    )
    ui._clear_call()


if __name__ == "__main__":
    assert __debug__ and len(sys.argv) <= 2
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else QA if QA != ROOT else ROOT / "build/mic44")
