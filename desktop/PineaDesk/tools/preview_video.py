"""Render actual desktop artwork with the synthetic tabletop, no sensors or calls."""

from pathlib import Path
import sys
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]
import buddy_ui as ui
from preview_voice import tabletop


def page(rgb, skin, pose, frame, seconds, state="listening", sheet="live"):
    pixels = ui.detail(
        skin,
        sheet,
        "",
        state,
        {},
        False,
        "",
        rgb,
        packed=True,
        remaining=seconds,
        pose=pose,
        frame=frame,
    )
    return Image.frombytes("RGB", (640, 480), pixels)


def lineup(pose, frame):
    row = Image.new("RGB", (472, 400), "#123F44")
    d = ImageDraw.Draw(row)
    for i, name in enumerate(ui._NAMES):
        x = 13 + i % 3 * 153
        y = 13 + i // 3 * 194
        tile = Image.frombytes("RGB", ui._PARTNER_SIZE, ui._partner_tile(i, pose, frame))
        row.paste(tile, (x, y))
        ui._center(d, x + 70, y + 161, name, 19, ui.PAPER, 132)
    return row


def gif(out, name, frames):
    pal = [pic.quantize(256, method=Image.Quantize.MEDIANCUT) for pic in frames]
    pal[0].save(
        out / name,
        save_all=True,
        append_images=pal[1:],
        loop=0,
        duration=130,
        optimize=False,
        disposal=1,
    )


def make():
    out = ROOT / "docs" / "system35"
    out.mkdir(parents=True, exist_ok=True)
    rgb = tabletop()
    page(rgb, 4, "wave", 3, 300, sheet="talk").save(out / "talk.png")
    page(rgb, 4, "tilt", 3, 289).save(out / "live.png")
    page(rgb, 5, "talk", 2, 142, "speaking").save(out / "speaking.png")
    page(rgb, 0, "surprise", 3, 7, "interrupted").save(out / "interrupted.png")
    page(None, 3, "tilt", 3, 300, "connecting").save(out / "connecting.png")
    lineup("talk", 2).save(out / "pets.png")
    scenes = (
        ("nod", "listening"),
        ("talk", "speaking"),
        ("wave", "speaking"),
        ("surprise", "interrupted"),
        ("heart", "speaking"),
    )
    gif(
        out,
        "live.gif",
        (
            page(rgb, 4, pose, f, 275 - i, state)
            for i, (pose, state) in enumerate(scenes)
            for f in range(8)
        ),
    )
    gif(
        out,
        "pets.gif",
        (
            lineup(pose, f)
            for pose in ("wave", "talk", "talk", "play", "eat", "nap")
            for f in range(8)
        ),
    )


if __name__ == "__main__":
    make()
