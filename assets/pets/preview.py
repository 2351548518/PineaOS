"""Render the same frames and mode panel that the two apps display."""

import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2] / "desktop/PineaDesk"
sys.path.insert(0, str(ROOT / "app"))
from buddy_cat import companion, NAMES
from desktop_ui import _center
import buddy_ui

OUT = ROOT / "docs" / "system32"


def make():
    OUT.mkdir(parents=True, exist_ok=True)
    base = Image.new("RGB", (640, 122), "#BDE2F0")
    for skin in (4, 5):
        picker = buddy_ui.render(
            base,
            status="off",
            cloud=False,
            opened=True,
            message="",
            source="local",
            pose="idle",
            frame=0,
            skin=skin,
            quota=0,
        )
        picker.save(OUT / ("picker-%d.png" % skin))
    frames = []
    durations = []
    pairs = [
        ("idle", "idle"),
        ("stretch", "joy"),
        ("play", "heart"),
        ("nap", "nap"),
        ("wave", "wave"),
    ]
    for poses in pairs:
        for f in range(8):
            pic = Image.new("RGB", (540, 270), "#F5F7F9")
            d = ImageDraw.Draw(pic)
            for i, pose in enumerate(poses):
                x = 270 * i
                d.rounded_rectangle(
                    (x + 6, 6, x + 263, 263), radius=24, fill=("#FFEAD9", "#DAEBFF")[i]
                )
                sprite = companion(4 + i, pose, f, 1, (164, 190))
                pic.paste(sprite, (x + 53, 20), sprite)
                _center(d, x + 135, 231, NAMES[4 + i], 23, ("#683E34", "#234368")[i], 200, True)
            frames.append(pic.quantize(colors=256, method=Image.Quantize.MEDIANCUT))
            durations.append(320 if f == 0 else 160 if pose == "nap" else 130)
    frames[0].save(
        OUT / "pets.gif",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        disposal=2,
        optimize=False,
    )


if __name__ == "__main__":
    make()
