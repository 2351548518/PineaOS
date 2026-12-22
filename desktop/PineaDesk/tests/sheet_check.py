"""Headless comparison on the real registry. No private or application frames."""

import sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "app"))
from tiles import sheet_data
from desktop_ui import Desktop
from registry import list_apps
from session import verified, NATIVE, managed_python


def check():
    apps = list_apps()
    for row in apps:
        row["managed"] = managed_python(row["id"]) or (row["id"] in NATIVE and verified(row["id"]))
    with TemporaryDirectory() as tmp:
        target = Path(tmp)
        for name, data in sheet_data(apps):
            (target / name).write_bytes(data)
        ui = Desktop()
        fixed = datetime.now()
        ui.clock = lambda: fixed
        for theme in range(4):
            ui.theme = theme
            live = []
            cached = []
            for page in range((len(apps) + 7) // 8):
                ui.sheets = None
                start = time.perf_counter()
                reference = ui.draw(apps, page)
                live.append(round(1000 * (time.perf_counter() - start), 1))
                hits = ui._hits.copy()
                start = time.perf_counter()
                ui.sheets = target
                test = ui.draw(apps, page)
                cached.append(round(1000 * (time.perf_counter() - start), 1))
                assert test.tobytes() == reference.tobytes() and ui._hits == hits
            print("theme", theme, "normal ms", live, "cache ms", cached, flush=True)
    print("All board icons and controls match")


if __name__ == "__main__":
    check()
