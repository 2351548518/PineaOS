"""Bake only the public desktop artwork. No device APIs or application frames."""

import zlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from desktop_ui import Desktop, _sheet_key, PRIORITY, PAGE_SIZE, GRID_END, WIDTH, HEIGHT


def sheet_data(apps):
    ui = Desktop()
    items = sorted(apps, key=lambda a: PRIORITY.get(a["id"], 2))
    count = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
    for page in range(min(count, 16)):
        entries = items[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
        key = _sheet_key(entries, page, count)
        ui.theme = 1
        im = ui.draw(items, page)
        payload = im.info["icons"] + im.crop((0, GRID_END, WIDTH, HEIGHT)).tobytes()
        if key != _sheet_key(entries, page, count):
            continue
        yield str(page) + ".rgbz", key.encode("ascii") + zlib.compress(payload, 1)


def generate(destination, write):
    from registry import list_apps
    from session import verified, NATIVE, managed_python

    destination.mkdir(exist_ok=True, mode=0o755)
    if (
        destination.resolve() != destination
        or destination.stat().st_uid
        or destination.stat().st_mode & 0o022
    ):
        raise RuntimeError("Unexpected artwork directory")
    apps = list_apps()
    for row in apps:
        row["managed"] = managed_python(row["id"]) or (row["id"] in NATIVE and verified(row["id"]))
    total = 0
    for name, data in sheet_data(apps):
        write(destination / name, data)
        total += len(data)
    from desktop_ui import _panorama

    for style in range(4):
        key = _sheet_key([], style, 0)
        data = key.encode("ascii") + zlib.compress(_panorama(style).tobytes(), 1)
        write(destination / ("sky-" + str(style) + ".rgbz"), data)
        total += len(data)
    ui = Desktop()
    for entry in apps:
        if not entry["managed"]:
            continue
        if not entry["id"].isidentifier():
            continue
        key = _sheet_key([entry], 0, 1)
        strip = ui.transition(entry).crop((50, 84, 590, 282))
        data = key.encode("ascii") + zlib.compress(strip.tobytes(), 1)
        write(destination / ("open-" + entry["id"] + ".rgbz"), data)
        total += len(data)
    print("Desktop artwork", total, "bytes", flush=True)
