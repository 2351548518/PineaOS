"""Render just the header on PineaCam. No framebuffer, camera or network access."""

from pathlib import Path
from hashlib import sha256
import sys
import json
import time
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "qa39"
if not __debug__ or sys.argv[1:] not in (["--installed"], ["--staged"]):
    raise SystemExit("Use --staged or --installed")
live = sys.argv[1] == "--installed"
pins = json.loads((ROOT / "tools" / "pins_status_bar.json").read_bytes())["new"]
app = Path("/maixapp/apps/pinea_desk") if live else QA / "app"
state = Path("/run/pineadesk/state")
if live:
    before = state.read_text().split()
    binary = Path("/proc") / str(int(before[0])) / "exe"
else:
    binary = QA / "native" / "frontend21"
for source in ("main.py", "desktop_ui.py", "pacing.py", "buddy_ui.py"):
    assert sha256((app / source).read_bytes()).hexdigest() == pins[source], source
assert sha256(binary.read_bytes()).hexdigest() == pins["frontend21"]
sys.path.insert(0, str(app))
import desktop_ui
import pacing
import buddy_ui

status = pacing.HomeMeters().poll(time.monotonic())
print(sys.argv[1], "percent, charging, wifi", status)
ui = desktop_ui.Desktop()
ui.link_status = status
ui.refresh_banner()
base = ui.banner[1]
box = (547, 10, 630, 106)
for skin in range(6):
    pet = buddy_ui.render(
        base,
        status="off",
        cloud=False,
        opened=False,
        message="要一起玩吗？",
        source="local",
        pose="idle",
        frame=0,
        skin=skin,
        quota=120,
    )
    assert pet.crop(box).tobytes() == base.crop(box).tobytes()
    if skin == 4:
        pet.save(QA / "header.png")
print("six skins leave the status tile visible, size", base.size)
atlas = Image.new("RGB", (7 * 96, 110))
for i, value in enumerate(
    (
        status,
        (100, False, 3),
        (100, True, 2),
        (16, False, 1),
        (0, False, 0),
        (None, False, -2),
        (88, True, -1),
    )
):
    ui.link_status = value
    ui.refresh_banner()
    atlas.paste(ui.banner[1].crop((544, 0, 640, 110)), (96 * i, 0))
atlas.save(QA / "board-states.png")
if live:
    assert state.read_text().split()[0] == before[0]
    print("installed frontend and sources match, frontend pid", before[0])
print("status render passed")
