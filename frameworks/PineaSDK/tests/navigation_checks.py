"""Offline ARM64 route checks. Load installed Rust libraries with inert data.

Use --candidate for a staged runtime/desktop and --installed for live code.
No display, device input, adapters, network or media are opened. In particular
the gallery gets no tick, so it cannot scan any directory.
"""

from collections import deque
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

LEFT = ((4, 207, True), (134, 215, True), (0, 0, False))
RIGHT = ((635, 219, True), (495, 211, True), (0, 0, False))
CANCEL = ((4, 213, True), (49, 213, True), (0, 0, False))
SERVICES = {"app_store", "maixhub", "modelbest_update", "picoclaw"}
MODELS = {
    "local_chat",
    "local_vlm",
    "map_ocr_cam2",
    "map_omni_cam2",
    "map_vision_cam2",
    "map_voxcpm_cam2",
    "image_generation",
    "speech",
}
SYSTEM = {"settings", "photos"}


class Adapter:
    def request(self, key, value):
        if key == "back":
            return "sheet", "root\tDemo\tOffline"
        if key not in {"model", "freeze", "settings", "benchmark_history"}:
            raise AssertionError(("Unplanned action", key))
        return None


def nested(page):
    name = page.name
    if name in MODELS:
        page.event(1, 530, 44)  # model options
    elif name in SERVICES:
        page.event(5, data=b"sheet\npage\tOptions\tOffline")
    elif name == "benchmark":
        page.event(1, 530, 45)  # history, no run
    elif name == "camera":
        page.event()
        page.event(5, data=b"frame\n24")
        page.event(1, 527, 423)  # preview settings
        page.event(1, 110, 125)  # values
        return 2
    elif name == "settings":
        page.event(1, 115, 122)
    elif name == "mouse":
        page.event(1, 520, 48)  # local consent dialog only
    elif name == "gesture_classifier":
        page.event()
        page.event(5, data=b"frame\n320 224 15")
        page.event(1, 301, 42)  # gesture guide
    elif name == "http_file_browser":
        page.event(5, data=b"addresses\n127.0.0.1")
        page.event(1, 245, 413)
    elif name in ("rtsp_stream", "webrtc_stream"):
        page.event(1, 305, 430)  # pending confirmation, never accepted
    elif name == "imu_ahrs":
        page.event(5, data=b"sample\n10 0 0 1 0.1 0.2 -0.05 0 0 0 31")
        page.event(1, 545, 435)  # local dialog, no calibration
    else:
        return 0
    return 1


def contact(page, row, edge):
    for sample in row:
        page.touch(*sample, edge=edge)


class Touch:
    """Simulate the read/pop_back contract, using the desktop's real filter."""

    def __init__(self, events, nav):
        self.events = deque(events)
        self.back = False
        self.count = 0
        self.route = nav.EdgeFilter(self.notify)

    def notify(self, action):
        assert action == "back" and not self.back, action
        self.back = True

    def read(self):
        assert self.events, "No exit after expected strokes"
        return self.route(*self.events.popleft())

    def pop_back(self):
        flag, self.back = self.back, False
        self.count += int(flag)
        return flag


def check(runtime, nav, names):
    assert runtime.BACK_INPUT == 1
    assert set(names) == set(runtime.CLIENTS) | SYSTEM and len(names) == 51
    counters = {"local": 0, "managed": 0, "system": 0, "nested": 0}

    # Keep native pd_start/pd_event/pd_close, substituting only guest-device
    # interactions and drawing. No physical device or user data is reachable.
    class Page(runtime.Application):
        def __init__(self, name, screen=None, adapter=None):
            assert adapter is None  # No live adapter or special flow in this test.
            super().__init__(name, screen, adapter=Adapter())
            self.trace = []
            if name in SERVICES:
                self.event(5, data=b"sheet\nroot\tDemo\tOffline")

        def event(self, op=0, *args, **kw):
            if op in (1, 2, 3, 4):
                self.trace.append(op)
            return super().event(op, *args, **kw)

        def frame(self, borrowed=False):
            self.dirty = False
            return bytes(640 * 480 * 3) if not borrowed else b""

        def poll(self):
            pass

    def nothing(*args, **kwargs):
        pass

    with (
        patch.object(runtime, "Application", Page),
        patch.object(runtime, "time", NS(monotonic=runtime.time.monotonic, sleep=nothing)),
    ):
        for name in sorted(names):
            try:
                with Page(name) as page:
                    depth = nested(page)
                    if depth:
                        counters["nested"] += 1
                    for stroke in (LEFT, RIGHT)[:depth]:
                        assert page.result is None
                        page.dirty = False
                        contact(page, stroke, nav.edge)
                        assert page.result is None and page.dirty, "Lost child page"
                    contact(page, LEFT, nav.edge)
                    assert page.result == "home", "Did not reach home"
                for swipe in (LEFT, RIGHT):
                    with Page(name) as page:
                        contact(page, CANCEL, runtime._standalone_edge)
                        assert not page.trace and not page.result
                        contact(page, swipe, runtime._standalone_edge)
                        assert page.trace == [4] and page.result == "home"
                    counters["local"] += 1
                    if name in SYSTEM:
                        # Actual in-process visit, status and gallery return paths.
                        rows = deque([(0, 0, False), *CANCEL, *swipe])
                        read = rows.popleft
                        host = NS(
                            screen=None,
                            touch=NS(read=read, read0=read),
                            ending=False,
                            app=NS(need_exit=lambda: False),
                            reveal_page=nothing,
                            tile_center=nothing,
                            bar=None,
                            output=nothing,
                            buffer=None,
                            activity_tick=nothing,
                            standby=NS(maintain=nothing),
                            wait_desktop=nothing,
                            ui=NS(settings=False),
                            return_page=nothing,
                        )
                        shim = NS(NEXT=NS(exists=lambda: False))
                        with patch.dict(sys.modules, {"native_return": shim}):
                            runtime.visit(host, nothing, {"id": name})
                        assert not rows and host.wait_lift and not host.ui.settings
                        counters["system"] += 1
                    else:
                        touch = Touch((*CANCEL, *swipe), nav)
                        screen = NS(pinea_rgb=True, show_rgb=nothing)
                        stub = NS(
                            app=NS(need_exit=lambda: False),
                            image=None,
                            display=NS(Display=lambda: screen),
                            touchscreen=NS(TouchScreen=lambda: touch),
                        )
                        with patch.dict(sys.modules, {"maix": stub}):
                            assert runtime.run_direct(name) == "home"
                        assert not touch.events and touch.count == 1 and not touch.back
                        counters["managed"] += 1
            except Exception as exc:
                raise AssertionError("Navigation failed for " + name) from exc
    print("PASS", len(names), "Rust pages, left and right edges", counters)


def main():
    if not __debug__ or sys.argv[1:] not in (["--candidate"], ["--installed"]):
        raise SystemExit("use --candidate or --installed on ARM64")
    apps = Path("/opt/pineacam/apps16").resolve(strict=True)
    if sys.argv[1] == "--installed":
        sdk, desk = apps / "sdk", Path("/maixapp/apps/pinea_desk")
    else:
        sdk = Path(__file__).resolve().parents[1] / "app"
        desk = Path(__file__).resolve().parents[3] / "desk/app"
    sys.path[:0] = [str(sdk), str(desk)]
    import pinea_runtime as runtime
    import navigation

    assert Path(runtime.__file__).resolve().parent == sdk
    assert Path(navigation.__file__).resolve().parent == desk
    runtime.ROOT = apps
    names = [p.parent.name for p in apps.glob("*/libapp.so")]
    check(runtime, navigation, names)


if __name__ == "__main__":
    main()
