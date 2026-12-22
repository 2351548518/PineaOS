"""Render public installed icons, with illustrative clock and buddy. No display capture or input."""

import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from desktop_ui import Desktop
from buddy_ui import render
from registry import list_apps
from session import managed_python
import pacing


def render_example():
    ui = Desktop()
    apps = list_apps()
    for row in apps:
        row['managed'] = managed_python(row['id'])
    ui.clock = lambda: datetime(2026, 12, 19, 9, 41)
    for n in (1, 3):
        ui.theme = n
        im = ui.draw(apps)
        pic = render(
            im,
            status="on",
            cloud=False,
            opened=False,
            message="早上好！",
            source="local",
            pose="joy",
            frame=2,
            skin=0,
            quota=6,
        )
        pic.save("shell12-board-" + str(n) + ".png")
    ui.theme = None
    ui.settings = True
    ui.metrics = pacing.snapshot()
    ui.draw(apps).save("shell12-control.png")


if __name__ == "__main__":
    render_example()
