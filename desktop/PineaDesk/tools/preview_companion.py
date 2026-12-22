"""Render the production UI on a PC with entirely fictitious in-memory examples."""

from pathlib import Path
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui


def make():
    out = ROOT / "docs" / "system33"
    out.mkdir(parents=True, exist_ok=True)
    stats = dict(mood="开心", bond="玩伴", count=32, days=5, level=3, habit="午后击掌", quiet=False)
    base = Image.new("RGB", (640, 480))
    thumb = Image.new("RGB", (192, 144), "#C8DFDE")
    avatar = buddy_ui._pet(4, "wave", 3)
    thumb.paste(avatar, (47, 18), avatar)
    buddy_ui.render(
        base,
        status="on",
        cloud=True,
        opened=True,
        message="",
        source="local",
        pose="idle",
        frame=0,
        skin=4,
        quota=120,
        preview=thumb.tobytes(),
    ).save(out / "panel.png")
    for page in ("memory", "talk", "say", "scene", "live"):
        buddy_ui.detail(
            4,
            page,
            "",
            "listening",
            stats,
            False,
            "今天准点下班，小鱼干归我！",
            thumb.tobytes() if page == "scene" else None,
        ).save(out / (page + ".png"))


if __name__ == "__main__":
    make()
