"""Offline on installed ARM64 shell. Only resident public launcher artwork."""

import sys, time, statistics
from pathlib import Path

if __name__ != "__main__" or not __debug__ or sys.argv[1:] != ["--offline"]:
    raise SystemExit(2)
base = Path("/maixapp/apps/pinea_desk")
sys.path.insert(0, str(base))
from registry import list_apps
from session import managed_python
from desktop_ui import Desktop
from shell_core import ColdImage, freeze

apps = list_apps()
assert len(apps) == 52
for row in apps:
    row["managed"] = managed_python(row["id"])
ui = Desktop()
ui.sheets = base / "tiles"
for kind, count in [("grid", 7), ("opening", 3)]:
    before = after = 0
    cold = []
    warm = []
    for i in range(count):
        pic = ui.draw(apps, i) if kind == "grid" else ui.transition(apps[i], "loading", "")
        assert pic.size == (640, 480) and pic.mode == "RGB"
        t = time.thread_time_ns()
        blob = freeze(pic)
        cold.append(round((time.thread_time_ns() - t) / 1e6, 2))
        assert isinstance(blob, ColdImage)
        before += len(pic.tobytes()) + len(pic.info.get("icons", b""))
        after += len(blob.pixels) + len(blob.icons or b"")
        for _ in range(3):
            t = time.thread_time_ns()
            restored = blob.restore()
            warm.append(round((time.thread_time_ns() - t) / 1e6, 2))
            assert pic.tobytes() == restored.tobytes() and pic.info == restored.info
    print(
        kind,
        count,
        "packed RGB + icons",
        before,
        "LZ4",
        after,
        "median CPU ms compress",
        statistics.median(cold),
        "restore",
        statistics.median(warm),
        "pixel match",
    )
