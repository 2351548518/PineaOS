"""Render a synthetic desktop from the same banner and companion code as the board."""

from datetime import datetime
from pathlib import Path
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from desktop_ui import Desktop
import buddy_ui

TILES = (
    ("ocr", "文字识别"),
    ("modelbest_update", "AI 固件更新"),
    ("classifier", "AI 分类器"),
    ("desktop_monitor", "桌面监视器"),
    ("detector", "AI 检测器"),
    ("image_generation", "图像生成"),
    ("face_emotion", "人脸情绪"),
    ("face_recognizer", "人脸识别"),
)


def make():
    ui = Desktop()
    apps = [
        dict(id="minicpm_go" if i == 0 else f"demo{i}", name="应用", icon="", managed=True)
        for i in range(52)
    ]
    apps[8:16] = [dict(id=k, name=v, icon="", managed=True) for k, v in TILES]
    out = ROOT / "docs" / "system39"
    out.mkdir(exist_ok=True, parents=True)

    def page(status, skin, hr):
        ui.clock = lambda: datetime(2026, 12, 19, hr, 18)
        ui.link_status = status
        return buddy_ui.render(
            ui.draw(apps, 1),
            status="on",
            cloud=skin != 3,
            opened=False,
            message="要一起玩吗？",
            source="local",
            pose="idle",
            frame=0,
            skin=skin,
            quota=120,
        )

    page((99, False, 4), 3, 10).save(out / "home.png")
    page((99, False, 4), 4, 19).save(out / "evening.png")
    examples = (
        (99, False, 4),
        (75, False, 3),
        (62, True, 2),
        (100, True, 1),
        (16, False, 0),
        (0, False, -1),
        (None, False, -2),
        (100, False, 4),
    )
    atlas = Image.new("RGB", (704, 448))
    for i, status in enumerate(examples):
        crop = page(status, 4, (10, 17, 19, 6)[i // 2]).crop((548, 4, 636, 116))
        atlas.paste(
            crop.resize((176, 224), Image.Resampling.LANCZOS), (176 * (i % 4), 224 * (i // 4))
        )
    atlas.save(out / "states.png")


if __name__ == "__main__":
    make()
