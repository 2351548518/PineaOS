"""Preview the shipped video call surfaces with a synthetic tabletop."""

from pathlib import Path
import sys
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui as ui


def tabletop():
    # Draw at 3x resolution. This script never imports any capture or network API.
    im = Image.new("RGB", (576, 432), "#D4E6DF")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 250, 576, 432), "#FBD9AF")
    d.polygon([(576, 84), (576, 432), (32, 432), (128, 400), (320, 254)], "#FFECC8")
    d.rounded_rectangle((34, -28, 278, 178), 19, "#FFFFF6")
    d.rectangle((48, 0, 264, 159), "#A6DADF")
    d.rectangle((48, 83, 264, 93), "#FFFFF6")
    d.rectangle((150, 0, 160, 159), "#FFFFF6")
    d.ellipse((292, 266, 526, 308), "#E5B989")
    for x, y, s in ((463, 86, 1), (355, 115, -1), (500, 171, 1), (340, 187, -1), (396, 66, -1)):
        d.line([(410, 227), (x, y)], "#436A59", 7)
        d.ellipse((x - 43, y - 27, x + 43, y + 27), "#5D9F72" if s > 0 else "#78B58D")
    d.rounded_rectangle((339, 201, 483, 290), 19, "#C56943")
    d.rounded_rectangle((327, 188, 495, 216), 9, "#E88052")
    d.ellipse((82, 320, 416, 388), "#E1B184")
    d.rounded_rectangle((230, 210, 346, 333), 45, outline="#CF6861", width=24)
    d.rounded_rectangle((86, 176, 283, 359), 44, "#E57C73")
    d.ellipse((86, 143, 283, 219), "#FFF0D4")
    d.ellipse((98, 155, 271, 210), "#743F38")
    d.ellipse((106, 161, 264, 206), "#965843")
    d.ellipse((142, 271, 158, 288), "#562F32")
    d.ellipse((207, 271, 223, 288), "#562F32")
    d.arc((167, 273, 198, 301), 4, 176, "#562F32", 6)
    return im.resize((192, 144), Image.Resampling.LANCZOS).tobytes()


def make():
    out = ROOT / "docs" / "system34"
    out.mkdir(exist_ok=True, parents=True)
    rgb = tabletop()
    for filename, page, state, remaining in (
        ("talk", "talk", "", 60),
        ("live", "live", "listening", 42),
        ("speaking", "live", "speaking", 18),
        ("interrupted", "live", "interrupted", 7),
        ("connecting", "live", "connecting", 60),
    ):
        frame = ui.detail(
            4,
            page,
            "",
            state,
            {},
            False,
            "",
            None if state == "connecting" else rgb,
            remaining=remaining,
            packed=True,
        )
        Image.frombytes("RGB", (640, 480), frame).save(out / (filename + ".png"))


if __name__ == "__main__":
    make()
