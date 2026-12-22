"""Test deployed artwork against the installed app registry, outside the installer."""

from pathlib import Path
import sys, time

APP = Path("/maixapp/apps/pinea_desk")
sys.path.insert(0, str(APP))


def artwork():
    from registry import list_apps
    from session import NATIVE, managed_python, verified
    import desktop_ui as ui
    import native_blit

    if Path(ui.__file__).resolve().parent != APP:
        raise RuntimeError("Wrong module root")
    if not native_blit.available() or not all(
        hasattr(native_blit._lib, name)
        for name in ("pinea_paging_header", "pinea_rgba_to_rgb", "pinea_paging_layers")
    ):
        raise RuntimeError("Missing compiled compositor")
    if not (APP / "buddy_cat.rgbz").is_file():
        raise RuntimeError("Missing pet animations")
    items = sorted(list_apps(), key=lambda a: ui.PRIORITY.get(a["id"], 2))
    for x in items:
        name = x["id"]
        x["managed"] = managed_python(name) or (name in NATIVE and verified(name))
    count = (len(items) + ui.PAGE_SIZE - 1) // ui.PAGE_SIZE
    desktop = ui.Desktop()
    desktop.sheets = APP / "tiles"
    times = []
    for page in range(min(count, 16)):
        rows = items[page * ui.PAGE_SIZE : (page + 1) * ui.PAGE_SIZE]
        desktop.page, desktop.pages = page, count
        target = ui.Image.new("RGB", (640, 480))
        t = time.monotonic()
        if not desktop._load_sheet(target, rows, 1):
            raise RuntimeError(f"Rebuild artwork for page {page + 1} before deployment")
        times.append(round(1000 * (time.monotonic() - t), 1))
    for style in range(4):
        if (
            ui._packed(
                desktop.sheets / f"sky-{style}.rgbz", (640, 480), ui._sheet_key([], style, 0)
            )
            is None
        ):
            raise RuntimeError("Invalid panorama")
    for x in items:
        if x["managed"] and not ui._packed(
            desktop.sheets / ("open-" + x["id"] + ".rgbz"), (540, 198), ui._sheet_key([x], 0, 1)
        ):
            raise RuntimeError("Bad startup artwork " + x["id"])
    print(
        "Installed Rust compositor and page caches OK",
        len(times),
        "pages, load ms",
        times,
        flush=True,
    )
    if "--preview" in sys.argv:
        from buddy_ui import render
        from datetime import datetime

        desktop.clock = lambda: datetime(2026, 12, 19, 10, 18)
        desktop.theme = 1
        page = desktop.draw(items)
        pic = render(
            page,
            status="on",
            cloud=False,
            opened=False,
            message="",
            source="local",
            pose="idle",
            frame=3,
            skin=3,
            quota=6,
            hand="wave",
            waves=1,
        )
        pic.save(Path(__file__).resolve().parents[1] / "desk15.png")


if __name__ == "__main__":
    artwork()
