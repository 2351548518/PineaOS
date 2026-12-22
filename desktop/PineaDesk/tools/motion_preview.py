"""Offline preview. Only generated desktop pictures and a mock chat may be used."""

from datetime import datetime
import argparse
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from desktop_ui import Desktop
from motion import opening, waiting, returning, paging


def samples():
    names = [
        ("minicpm_go", "MiniCPM Go"),
        ("benchmark", "跑分"),
        ("camera", "相机"),
        ("photos", "相册"),
        ("settings", "设置"),
        ("imu", "姿态解算"),
        ("scan_qrcode", "扫码"),
        ("ocr", "文字识别"),
        ("voice", "语音助手"),
        ("vision", "图像理解"),
        ("terminal", "终端"),
        ("face", "人脸识别"),
        ("video", "播放器"),
        ("clock", "时钟"),
        ("detector", "目标检测"),
        ("folder", "文件管理"),
    ]
    items = [dict(id=id, name=name, icon="", managed=i < 2) for i, (id, name) in enumerate(names)]
    desktop = Desktop()
    desktop.clock = lambda: datetime(2026, 12, 19, 15, 30)
    home = desktop.draw(items, 0)
    other = desktop.draw(items, 1)
    loading = desktop.transition(items[0])
    # A synthetic foreground made of simple vector blocks, never a screenshot.
    foreground = Image.new("RGB", (640, 480), "#E8F3F3")
    d = ImageDraw.Draw(foreground)
    d.rounded_rectangle((18, 16, 622, 86), radius=24, fill="white")
    d.ellipse((31, 28, 76, 73), fill="#2B8172")
    d.rounded_rectangle((94, 43, 244, 57), radius=6, fill="#46637B")
    for x, y, w, color in [
        (210, 105, 405, "#B7E0D7"),
        (24, 206, 440, "white"),
        (24, 304, 374, "white"),
        (58, 400, 524, "#1D8975"),
    ]:
        d.rounded_rectangle((x, y, x + w, y + 66), radius=23, fill=color)
    return home, loading, foreground, other


def sequences(samples):
    home, loading, foreground, other = samples
    center = (87, 168)
    return (
        ("opening", lambda p: opening(home, loading, center, p)),
        ("waiting", lambda p: waiting(loading, p * 1.2)),
        ("returning", lambda p: returning(foreground, home, center, p)),
        ("paging", lambda p: paging(home, other, 1, p)),
    )


def overview():
    sheet = Image.new("RGB", (5 * 240 + 24, 4 * 180 + 20), "#CFD9DF")
    for row, (_, render) in enumerate(sequences(samples())):
        for i, p in enumerate((0, 0.25, 0.5, 0.75, 1)):
            frame = render(p).resize((240, 180), Image.Resampling.LANCZOS)
            sheet.paste(frame, (4 + i * 244, 4 + row * 184))
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "motion")
    parser.add_argument("--board-demo", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    if args.board_demo:
        # Use code-rendered UI fixtures, never the running device framebuffer.
        def picture(path):
            with Image.open(path) as img:
                return img.convert("RGB")

        chat_path = ROOT.parents[1] / "agent/MiniCPM_Go/docs/home.png"
        local = [
            ROOT / "docs" / (n + ".png") for n in ("desktop", "transition", "second", "settings")
        ]
        if all(p.is_file() for p in (*local, chat_path)):
            home, card, second, settings = map(picture, local)
            chat = picture(chat_path)
        else:
            # Public checkouts do not ship the original board UI snapshots.
            print("Using synthetic demo frames (local snapshots not installed).")
            home, card, chat, second = samples()
            settings = home
        center = (87, 168)
        frames = []
        durations = []

        def add(frame, ms):
            frames.append(frame.resize((480, 360), Image.Resampling.LANCZOS))
            durations.append(ms)

        from motion import pressed
        from pacing import finger

        add(home, 750)
        add(pressed(home, (16, 122, 159, 247)), 180)
        for n in range(1, 9):
            add(opening(home, card, center, n / 8), 30)
        for n in range(1, 16):
            add(waiting(card, 0.08 * n), 80)
        add(chat, 800)
        for n in range(1, 8):
            add(returning(chat, home, center, n / 7), 30)
        add(home, 530)
        for distance in (15, 38, 64, 95, 117, 131, 131, 116, 89, 44, 14, 0):
            add(paging(home, second, 1, finger(distance)), 40)
        add(home, 240)
        for distance in (16, 62, 118, 170, 235, 304, 360):
            add(paging(home, second, 1, finger(distance)), 30)
        p = finger(360)
        for n in range(1, 7):
            add(paging(home, second, 1, p + (1 - p) * n / 6), 30)
        add(second, 500)
        for n in range(1, 11):
            add(paging(second, home, -1, n / 10), 30)
        add(home, 380)
        add(settings, 1450)
        frames[0].save(
            args.output / "motion.gif",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=0,
            disposal=2,
        )
        return
    overview().save(args.output / "overview.png")
    frames = []
    durations = []
    for name, render in sequences(samples()):
        steps = 24 if name == "waiting" else 10
        for i in range(steps + 1):
            frames.append(render(i / steps))
            durations.append(50 if name == "waiting" else 30)
        if name != "waiting":
            durations[-1] = 340
    frames[0].save(
        args.output / "demo.gif",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        disposal=2,
    )
    print(args.output)


if __name__ == "__main__":
    main()
