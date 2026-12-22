"""Generate live subtitle examples with scripted replies and a synthetic preview."""

from pathlib import Path
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]
import buddy_ui as ui
from preview_voice import tabletop
from preview_video import gif


def page(rgb, text, frame=2, speaker="pet", status="speaking", seconds=266, pose="talk"):
    data = ui.detail(
        4,
        "live",
        "",
        status,
        {},
        False,
        "",
        rgb,
        packed=True,
        remaining=seconds,
        pose=pose,
        frame=frame,
        caption=text,
        speaker=speaker,
    )
    return Image.frombytes("RGB", (640, 480), data)


def make():
    out = ROOT / "docs" / "system36"
    out.mkdir(parents=True, exist_ok=True)
    rgb = tabletop()
    reply = "这个红杯子笑得好开心呀！它是不是也听懂了刚才的笑话？"
    page(rgb, reply).save(out / "speaking.png")
    page(rgb, "你看，我的杯子像不像在笑？", 3, "user", "listening", 270, "tilt").save(
        out / "user.png"
    )
    reply += "要不要给它取个名字？我觉得叫它小红豆就挺可爱的。"
    page(rgb, reply, 4, pose="wave", seconds=263).save(out / "scroll.png")

    def frames():
        for i in range(68):
            text = reply[: max(1, i)]
            pose = (
                "talk"
                if i < 25
                else "joy"
                if i < 33
                else "talk"
                if i < 48
                else "wave"
                if i < 56
                else "nod"
            )
            yield page(
                rgb,
                text,
                i % 8,
                seconds=270 - i // 8,
                pose=pose,
                status="speaking" if i < 58 else "listening",
            )

    gif(out, "subtitles.gif", frames())
    ui._clear_call()


if __name__ == "__main__":
    make()
