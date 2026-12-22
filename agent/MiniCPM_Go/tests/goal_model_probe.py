"""Generated screens, no device input or owner data. Only --map requests real inference."""

from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont

GOAL = "点击 NEXT 切换到第二页，看到 Page 2 / 2 时完成"
RECT = ((38, 173, 285, 304), (355, 173, 602, 304))


def sample(page, right=False, total=2):
    image = Image.new("L", (640, 480), 246)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(
        "C:/Windows/Fonts/arial.ttf" if sys.platform == "win32" else "DejaVuSans.ttf", 40
    )
    draw.text((320, 78), "Page " + str(page) + " / " + str(total), anchor="mm", font=font, fill=24)
    for idx, box in enumerate(RECT):
        label = ("NEXT" if page < total else "END") if idx == right else "INFO"
        draw.rounded_rectangle(box, 16, fill=42)
        draw.text(
            ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2),
            label,
            anchor="mm",
            font=font,
            fill=255,
        )
    return image


def hit(row, right):
    if len(row) != 2:
        return False
    x, y = row
    l, t, r, b = RECT[int(right)]
    return l <= x <= r and t <= y <= b


def exercise(operator, right):
    page = 1
    sent = []

    def send(row):
        nonlocal page
        print("synthetic action", row, flush=True)
        assert page == 1 and hit(row, right), "wrong target in generated scene"
        sent.append(row)
        page = 2

    def report(label, n):
        print("step", n, label, flush=True)

    result = operator.run(
        lambda: sample(page, right),
        lambda sec: None,
        send,
        report,
        GOAL,
        "imu_ahrs",
        lambda: None,
        limit=1,
    )
    assert page == 2 and len(sent) == 1 and result["calls"] == 3 and result["steps"] == 1
    print(
        "PASS generated",
        "right" if right else "left",
        "target plus new-screen verification",
        flush=True,
    )
    return sent[0]


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["--map"], ["--map", "left"], ["--map", "right"]):
        raise SystemExit("Use --map [left|right] for synthetic MAP test")
    sys.path.insert(0, "/maixapp/apps/minicpm_go")
    import goal_operator

    for side in ("left", "right"):
        if len(sys.argv) == 2 or sys.argv[2] == side:
            exercise(goal_operator, side == "right")
