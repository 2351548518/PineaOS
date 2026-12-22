"""Render a public illustration from installed icons. Never open a device or read app sessions."""

from pathlib import Path
from datetime import datetime
from tempfile import TemporaryDirectory
import sys

APP = Path("/maixapp/apps/pinea_desk")
sys.path.insert(0, str(APP))
from PIL import Image, ImageChops
from registry import list_apps
from session import NATIVE, managed_python, verified
from buddy_ui import render
from desktop_ui import Desktop
import overview, motion, native_blit


def demo(dest):
    items = list_apps()
    for x in items:
        name = x["id"]
        x["managed"] = managed_python(name) or (name in NATIVE and verified(name))
    d = Desktop()
    d.theme = 1
    d.clock = lambda: datetime(2026, 12, 19, 10, 18)
    d.sheets = APP / "tiles"
    a, b = d.draw(items, 0), d.draw(items, 1)

    def pose(img, p, f):
        return render(
            img,
            status="on",
            cloud=False,
            opened=False,
            message="要一起玩吗？",
            source="local",
            pose=p,
            frame=f,
            skin=3,
            quota=6,
        )

    still = pose(a, "tilt", 4)
    still.save(dest / "desk15.png")
    with TemporaryDirectory() as temp:
        for app in ("settings", "benchmark", "minicpm_go"):
            overview.record(Path(temp), app)
        recent = overview.Overview(d, {x["id"]: x for x in items}, Path(temp), False)
        recent.draw().save(dest / "overview15.png")
    header = pose(d.banner[1], "idle", 0).tobytes()
    fast = native_blit.prepare_paging(
        a.tobytes(), b.tobytes(), 1, header=header, layers=motion.planes(a, b)
    )

    def sample(p):
        block = fast(p)
        img = Image.frombytes("RGB", (640, 480), block)
        assert block[: 122 * 1920] == header
        if 0 < p < 1:
            reference = motion.paging(a, b, 1, p)
            assert block[122 * 1920 : 387 * 1920] == reference.crop((0, 122, 640, 387)).tobytes()
        return img

    sample(0.5).save(dest / "halfway15.png")
    # A shared indexed palette keeps the unchanging backdrop stable in the GIF.
    atlas = Image.new("RGB", (640, 960))
    atlas.paste(still, (0, 0))
    atlas.paste(b, (0, 480))
    palette = atlas.resize((320, 480)).quantize(256)
    frames = []
    delays = []

    def push(pic, duration):
        frames.append(pic.quantize(palette=palette, dither=Image.Dither.NONE))
        delays.append(duration)

    push(sample(0), 520)
    for f in range(1, 8):
        push(pose(a, "tilt", f), 130)
    push(sample(0), 240)
    for j in range(1, 17):
        push(sample(j / 16), 40)
    push(sample(1), 430)
    for f in range(1, 8):
        push(pose(b, "wave", f), 115)
    push(sample(1), 220)
    for j in range(15, 0, -1):
        push(sample(j / 16), 40)
    frames[0].save(
        dest / "paging15.gif",
        save_all=True,
        append_images=frames[1:],
        loop=0,
        optimize=False,
        duration=delays,
    )
    print(
        "Validated all moving grids, header and fixed background. Illustration frames", len(frames)
    )


if __name__ == "__main__":
    demo(Path(__file__).resolve().parents[1])
