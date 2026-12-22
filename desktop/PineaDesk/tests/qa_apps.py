"""Read-only business checks. No system touch injection, personal files or screen capture.

Use --local-fixtures for the offline paths. --idle-business also starts the verified
benchmark menu and IMU application with individual private desktop surfaces. The
only tap is a single Mode press on the menu's own simulated input channel.
"""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

BASE = Path(__file__).resolve().parents[1]
INSTALLED = Path("/maixapp/apps")
BOARD = sys.argv[1:] == ["--idle-business"]
DESK = INSTALLED / "pinea_desk" if BOARD else BASE / "app"
GO = INSTALLED / "minicpm_go" if BOARD else BASE.parents[1] / "agent/MiniCPM_Go/app"
if not BOARD and not GO.is_dir():
    GO = BASE.parent / "MiniCPM_Go" / "app"  # flat board fixture
sys.path[:0] = [str(DESK), str(GO)]


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def entry(path, name):
    spec = importlib.util.spec_from_file_location(name, path / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def expect_frame(image):
    check(image.size == (640, 480) and image.mode == "RGB", "Unexpected surface")
    lo, hi = image.convert("L").getextrema()
    check(hi - lo > 80, "Unusable frame")


def settings(root):
    """Real press, preference store, mode flags and fresh Host, all under one temporary root."""
    import preferences, system_pages

    desk = entry(DESK, "qa_desk")
    opts = root / "options.json"
    save, read = preferences.save, preferences.read
    apps = [dict(id="test_card", name="QA", icon="", managed=False)]
    with (
        patch.object(desk, "STATE", root),
        patch.object(desk, "list_apps", return_value=apps),
        patch.object(desk.Host, "reload_overlay", return_value=None),
        patch.object(desk.Host, "paint", lambda self, image: expect_frame(image)),
        patch.object(preferences, "save", lambda theme, mode: save(theme, mode, opts)),
        patch.object(preferences, "read", lambda: read(opts)),
    ):
        (root / "software").touch()
        host = desk.Host(None, None, None, None)
        panel = system_pages.Settings(host)
        readings = system_pages.metrics(host)
        if BOARD:
            check(0 < readings["available"] <= readings["total"], "RAM metrics")
            check(
                0 <= readings["free"] <= readings["size"] and "uptime" in readings, "Storage/uptime"
            )
        expect_frame(panel.draw())
        check(system_pages.release(panel, 310, 371, 0, 0, 0) == "settings", "Open controls")
        host.ui.settings = True
        host.home()
        for x, theme in [(560, 3), (190, 0), (60, None), (439, 2)]:
            host.released(x, 316, 0, 0, 0.08)
            check(read(opts) == dict(theme=theme, mode="light"), "Theme persistence")
        for mode in ("cold", "full", "light"):
            host.released(531, 54, 0, 0, 0.08)
            check(read(opts) == dict(theme=2, mode=mode), "Quick-start persistence")
            loaded = desk.Host(None, None, None, None)
            check(
                loaded.ui.theme == 2
                and loaded.ui.warm == (mode != "cold")
                and loaded.ui.light == (mode == "light"),
                "Reloading saved options",
            )
            check((root / mode).exists(), "Mode state file")
        check(system_pages.release(panel, 8, 100, 110, 0, 110) == "home", "Settings back edge")
    print(
        "PASS settings: panel, four wallpaper selections, three mode changes and reloads (temporary options)",
        flush=True,
    )


def pictures(root):
    """Exercise the gallery and its image codecs entirely against program-generated pictures."""
    import system_pages as pages

    root.mkdir()
    for i in range(8):
        Image.new("RGB", (160, 120), (20 * i, 82, 160)).save(
            root / (str(i) + (".png", ".jpg", ".bmp")[i % 3])
        )
    Image.new("RGB", (64, 64)).save(root / ".hidden.png")
    if os.name == "posix":
        (root / "ignored.jpg").symlink_to(root / "1.jpg")
    store = {p.name: p.lstat().st_mtime_ns for p in root.iterdir()}
    page = pages.Gallery(root)
    check(len(page.items) == 8, "Gallery filters")
    while page.advance():
        pass
    check(len(page.thumbs) == 6 and all(page.thumbs.values()), "Thumbnail decode")
    expect_frame(page.draw())
    pages.release(page, 562, 421, 0, 0, 0)
    while page.advance():
        pass
    check(
        page.page == 1 and len(page.thumbs) == 2 and all(page.thumbs.values()), "Thumbnail paging"
    )
    pages.release(page, 109, 140, 0, 0, 0)
    expect_frame(page.draw())
    check(page.index == 6 and page.detail is not None, "Photo detail")
    pages.release(page, 314, 232, 0, 0, 0)
    check(page.zoom and page.draw().size == (640, 480), "Full-screen")
    pages.release(page, 7, 201, 98, 1, 99)
    check(not page.zoom and page.index == 6, "Zoom back")
    pages.release(page, 375, 214, -175, 0, 175)
    check(page.index == 7, "Next photo")
    pages.release(page, 637, 208, -125, 0, 125)
    check(page.index is None and page.page == 1, "Restore gallery page")
    check(store == {p.name: p.lstat().st_mtime_ns for p in root.iterdir()}, "Pictures modified")
    print(
        "PASS gallery: eight generated JPEG/PNG/BMP images, page, zoom, next, back; files unchanged",
        flush=True,
    )


def background_panel(root):
    """Run Go's event loop without the production harness, device media or network."""
    from desktop_ui import FONT

    if FONT:
        os.environ["GO_FONT"] = str(FONT)
    go = entry(GO, "qa_go")
    labels = []

    def provider(path, **kwargs):
        check(path == "background", "Unexpected Go request")
        job = dict(
            id="1",
            name="QA",
            kind="inventory",
            text="QA",
            due="1800000000",
            sid="1",
            model="",
            state="running",
            output="",
        )
        return dict(
            jobs=[job], recent=[dict(job, id="2", text="QA-RECENT", state="done")], memory_kb=5012
        )

    class Input:
        def __init__(self):
            self.sequence = iter(
                [(0, 0, 0), (495, 172, 1), (495, 172, 0), (495, 430, 1), (495, 430, 0)]
            )

        def activity_page(self):
            return "后台中心"

        def read(self):
            return next(self.sequence)

    class Surface:
        pinea_rgb = True
        frames = 0

        def show_rgb(self, raw):
            check(len(raw) == 640 * 480 * 3, "Go surface")
            self.frames += 1

    def status(*a, **kw):
        raise RuntimeError("Unexpected external operation")

    sdk = SimpleNamespace(
        app=SimpleNamespace(need_exit=lambda: False),
        image=object(),
        touchscreen=SimpleNamespace(TouchScreen=Input),
    )
    surface = Surface()
    original = go.Panel.text

    def record(panel, x, y, value, *a, **kw):
        labels.append(str(value))
        return original(panel, x, y, value, *a, **kw)

    with (
        patch.dict(sys.modules, {"maix": sdk}),
        patch.object(go, "call", provider),
        patch.object(go.background, "UI", root),
        patch.object(go.background, "remaining", return_value=0),
        patch.object(go.background, "launch", status),
        patch.object(go.Panel, "text", record),
        patch("socket.socket.connect", status),
        patch("subprocess.Popen", status),
    ):
        go.run(screen=surface)
    check(
        surface.frames >= 2
        and any("任务运行中" in v for v in labels)
        and any("盘点文件" in v and "QA-RECENT" in v for v in labels),
        "Go activity tab did not render",
    )
    print(
        "PASS Go event loop: background shortcut, recent results and home (fixture jobs only)",
        flush=True,
    )


def fixtures():
    with tempfile.TemporaryDirectory(prefix="pineadesk-qa13-") as d:
        root = Path(d).resolve()
        settings(root)
        pictures(root / "sample-images")
        background_panel(root)


class Menu:
    """Never expose a general pointer. Only a validated, stable Mode control can arm this press."""

    reads = 0
    initial = None
    candidate = None
    stable = 0
    done = False

    def available(self):
        return self.initial is not None and self.reads < 3

    def read(self):
        if not self.available():
            return 0, 0, 0
        self.reads += 1
        return 58, 448, self.reads <= 2

    def show(self, fmt, data):
        pic = Image.frombytes("RGBA" if fmt == b"Q" else "RGB", (640, 480), data).convert("RGB")
        if self.reads in (1, 2):
            return
        # Observe.signature uses converted VO luma (83 for both buttons, 31
        # on the backdrop). This private surface has the original RGB values.
        a, b = pic.getpixel((13, 466)), pic.getpixel((625, 466))
        gray = pic.convert("L")
        bg = gray.getpixel((320, 80))
        title = pic.crop((0, 168, 640, 262)).convert("L")
        marks = pic.crop((0, 270, 640, 351)).convert("L")
        if (
            a != b
            or not 49 <= gray.getpixel((13, 466)) <= 120
            or bg > 54
            or gray.getpixel((320, 380)) != bg
            or gray.crop((4, 4, 55, 55)).getextrema()[1] < 90
            or title.getextrema()[1] < 165
            or marks.getextrema()[1] < 80
            or pic.crop((7, 412, 135, 474)).convert("L").getextrema()[1] < 160
        ):
            self.candidate = None
            self.stable = 0
            if self.reads == 0:
                self.initial = None
            return
        # In-memory comparison of the public menu only. All frames die here.
        key = (title.tobytes(), marks.tobytes())
        self.stable = self.stable + 1 if key == self.candidate else 1
        self.candidate = key
        if self.stable < 3:
            if self.reads == 0:
                self.initial = None
            return
        if self.initial is None:
            self.initial = key
        elif self.reads == 3 and all(a != b for a, b in zip(key, self.initial)):
            self.done = True


class Imu:
    """Count valid surfaces only. No sensor values, images or hashes are retained."""

    frames = 0
    start = None
    done = False

    def available(self):
        return False

    def read(self):
        return 0, 0, 0

    def show(self, fmt, data):
        image = Image.frombytes("RGBA" if fmt == b"Q" else "RGB", (640, 480), data)
        lo, hi = image.convert("L").getextrema()
        if hi - lo < 60:
            return
        if self.start is None:
            self.start = time.monotonic()
        self.frames += 1
        if self.frames >= 6 and time.monotonic() - self.start >= 0.45:
            self.done = True


def menu_guards():
    """A malformed or changing scene must not arm the menu contact."""
    from PIL import ImageDraw

    p = Menu()
    im = Image.new("RGB", (640, 480), (22, 22, 22))

    def frames(count):
        for _ in range(count):
            p.show(b"R", im.tobytes())

    frames(4)
    check(not p.available() and not p.read()[2], "Black frame armed contact")
    draw = ImageDraw.Draw(im)
    draw.rectangle((5, 412, 130, 470), fill=(76, 76, 76))
    draw.rectangle((505, 412, 635, 470), fill=(76, 76, 76))
    for point in ((20, 20), (62, 446), (254, 206), (297, 320)):
        draw.point(point, fill="white")
    frames(2)
    check(not p.available(), "Unstable menu armed contact")
    frames(1)
    check(p.available(), "Stable menu not recognized")
    draw.point((625, 466), fill="red")
    frames(1)
    check(not p.available(), "Stale contact pending after lost menu")
    draw.point((625, 466), fill=(76, 76, 76))
    frames(3)
    check(
        [p.read() for _ in range(4)]
        == [(58, 448, True), (58, 448, True), (58, 448, False), (0, 0, 0)],
        "Not exactly one Mode press",
    )
    draw.point((304, 214), fill="white")
    frames(4)
    check(not p.done and not p.available(), "Title alone counted as success")
    draw.point((315, 320), fill="gray")
    frames(3)
    check(p.done and not p.available(), "Mode change not confirmed")
    print(
        "PASS menu guard: malformed, unstable, stale, one press, title-only and full change",
        flush=True,
    )


def private_session(name, probe, guard):
    import session

    check(name in ("benchmark", "imu_ahrs") and session.verified(name), "Unverified target")
    if name == "benchmark":
        from observe import BENCHMARK, WIDGETS, verify_file

        folder = INSTALLED / name
        verify_file(folder / "main.py", BENCHMARK)
        verify_file(folder / "benchmarks/widgets.py", WIDGETS)
    guard()
    until = time.monotonic() + 18
    with session.Session(name) as child:
        proc = child.proc
        due = 0
        while child.step(probe.show, probe, 0.035):
            now = time.monotonic()
            if now >= due:
                guard()
                due = now + 0.23
            if now >= until:
                raise TimeoutError(
                    f"No verified result from {name}, frames={child.frames}, "
                    f"press samples={getattr(probe, 'reads', 0)}"
                )
            if probe.done:
                child.request_stop()
        check(probe.done and child.finished and proc.wait(4) == 0, "Client failed: " + name)
    guard()
    if name == "benchmark":
        check(probe.reads == 3, "More than one press")
        print(
            "PASS benchmark: one Mode tap, changed title and indicator stable over three frames",
            flush=True,
        )
    else:
        print(
            "PASS imu_ahrs:",
            probe.frames,
            "nonblank frames; no calibration or stored readings",
            flush=True,
        )


def business():
    check(os.name == "posix" and os.getuid() == 0, "Run on an idle PineaCAM")
    import session

    sys.path.insert(0, str(BASE / "tools"))
    from verify_buddy import maintenance
    from activate import idle
    from device import only, DEVICE_OPEN, pressed, state, BUSY, PENDING, remaining, lamp, counts

    sys.path[:0] = [str(DESK), str(GO)]
    check(
        all(session.verified(n) for n in ("benchmark", "imu_ahrs", "minicpm_go")),
        "Unsupported build",
    )
    check(Path(session.__file__).parent.resolve() == DESK, "Use installed adapter")
    with maintenance():
        token = idle()

        def guard():
            check(
                only("pinea_desk") == token and state() == f"{token[0]} home", "Foreground changed"
            )
            check(
                not BUSY.exists() and not PENDING.exists() and not remaining(),
                "Media or handoff active",
            )
            check(counts() > 0 and lamp() > 0, "Display inactive")
            with DEVICE_OPEN() as f:
                check(not pressed(f.fileno()), "Physical input")

        guard()
        fixtures()
        private_session("benchmark", Menu(), guard)
        private_session("imu_ahrs", Imu(), guard)
        check(idle() == token, "Desktop changed")
        print("PASS same desktop, no system input sent", flush=True)


if __name__ == "__main__":
    if BOARD:
        business()
    elif sys.argv[1:] == ["--local-fixtures"]:
        fixtures()
        menu_guards()
    else:
        raise SystemExit("Use --local-fixtures or --idle-business")
