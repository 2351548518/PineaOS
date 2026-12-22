"""A generated two-state display. Never acquire a frame, device, or user data."""

from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, "/maixapp/apps/minicpm_go")
import observe


def sample(page):
    image = Image.new("L", (640, 480), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 39)
    draw.text((60, 55), "Test screen", font=font, fill=80)
    draw.text((74, 192), "Page " + str(page) + " / 2", font=font, fill=0)
    draw.rounded_rectangle((355, 320, 604, 423), 18, fill=32)
    draw.text((403, 346), "NEXT" if page == 1 else "END", font=font, fill=255)
    return image


def run():
    page = 1
    trail = []

    def send(i):
        nonlocal page
        assert i == 0 and page == 1
        page = 2

    def report(s, n):
        trail.append(s)
        print(n, s[:120])

    observe.visual(
        lambda: sample(page),
        lambda _: None,
        send,
        report,
        "切换到 Page 2，看到 Page 2 / 2 表示目标已达成",
        [[475, 365]],
        lambda: None,
    )
    assert page == 2 and trail[-1].startswith("模型判断达成")
    print("PASS generated screenshot, one decision, independent check on the new screen")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--map"]:
        raise SystemExit("Use --map for two model requests")
    run()
