"""Opt-in native previews only. No frames leave the process; no input device writes.
Run from the verified staging folder on a paired idle board after installation.
"""

import os, sys, time, signal
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = Path("/run/pineadesk")
LOG = ROOT / "surface-qa"
TICKET = ROOT / "surface-ticket"
APPS = (
    "camera",
    "classifier",
    "detector",
    "find_blobs",
    "line_tracking",
    "thermal_camera",
    "tof_camera",
    "app_store",
)
PATHS = {
    "left": (6, 195, 115, 0, "back"),
    "right": (637, 234, -116, 0, "back"),
    "bottom": (300, 469, 0, -126, "home"),
    "top": (312, 10, 0, 132, "settings"),
}


def batch(h, plan):
    import settings_surface as surface
    from shell_under_test import update_status

    def log(*parts):
        with LOG.open("a", encoding="ascii") as out:
            print(*parts, file=out)

    until = time.monotonic() + 15
    while time.monotonic() < until:
        if h.touch.read()[2]:
            return
        if TICKET.is_file() and TICKET.read_text() == str(os.getpid()):
            break
        time.sleep(0.026)
    else:
        return
    TICKET.unlink()
    old = surface.pump
    touched = False
    screen, touch = h.screen, h.touch

    def check():
        nonlocal touched
        if touch.read()[2]:
            touched = True
        return touched

    class Swipe:
        first = None

        def read(self):
            if check():
                return 0, 0, False
            if self.first is None:
                return 0, 0, False
            age = (time.monotonic() - self.first - 0.75) / 0.36
            if not 0 <= age < 1:
                return 0, 0, False
            x, y, dx, dy, _ = PATHS[edge]
            p = max(0.0, min(1.0, (age - 0.2) * 1.7))
            return x + round(dx * p), y + round(dy * p), True

        read0 = read

    def measured(mode, display, **kw):
        assert kw["touch"] is touch and kw["app"] == app and mode == "live"
        sim = Swipe()

        def show(data, i):
            display(data, i)
            if not i:
                sim.first = time.monotonic()

        show.idle = display.idle
        show.closing = display.closing
        show.restore = display.restore
        kw.update(touch=sim, stop_after=8.0)
        try:
            result = old(mode, show, **kw)
        except Exception as error:
            log(
                "ERROR",
                app,
                type(error).__name__,
                str(error)[:120].encode("ascii", "replace").decode(),
            )
            raise
        observed.append(result)
        log(app, edge, result)
        return result

    surface.pump = measured

    def no_handoff(*args):
        raise AssertionError("Unexpected compatibility route")

    h.handoff = no_handoff
    try:
        for app, edge in plan:
            assert app in APPS and not check() and not h.ending and not surface.NEXT.exists()
            observed = []
            log("choose", app, len(os.listdir("/proc/self/task")))
            backend, _ = surface.adapter(app)
            assert backend and backend.available(app)
            (index,) = [i for i, row in enumerate(h.apps) if row["id"] == app]
            h.page = index // 8
            h.home()
            ((l, t, r, b),) = [rect for rect, key in h.ui._hits if key == app]
            x, y = (l + r) // 2, (t + b) // 2
            assert h.ui.tap(x, y) == app and not check()
            h.released(x, y, 0, 0, 0.09)
            assert not h.confirm
            log("returned", app, h.ending, h.error, h.ui.settings)
            assert len(observed) == 1 and not check()
            r = observed[0]
            assert r["frames"] > 0 and r["navigation"] == PATHS[edge][-1] and r["delivered"] == 0
            assert r["elapsed_ms"] - r["frame_ms"] < 5090
            assert not h.ending and not h.error and h.screen is screen and h.touch is touch
            assert bool(h.ui.settings) == (edge == "top")
            if h.ui.settings:
                time.sleep(0.24)
                h.released(319, 472, 0, -106, 0.2)
            assert not h.ui.settings
            time.sleep(0.23)
        log("PASS", len(plan))
    except Exception as exc:
        import traceback

        log(
            "FAIL",
            app,
            edge,
            type(exc).__name__,
            traceback.extract_tb(exc.__traceback__)[-1].lineno,
        )
        if not h.ending and not touched:
            h.ui.settings = False
            h.home()
    finally:
        surface.pump = old
        del h.handoff


def exercise(plan):
    sys.path[:0] = [str(BASE / x) for x in ("tools", "app", "tests")]
    from verify_buddy import maintenance
    from activate import idle, wait_home
    from device import counts, lamp, DEVICE_OPEN, pressed, PENDING
    from install import APP, install, FILES, digest

    assert all(digest(APP / x) == digest(BASE / "app" / x) for x in FILES)
    entry = APP / "main.py"
    copy = APP / "shell_under_test.py"
    data = entry.read_bytes()
    wrapper = (
        "import sys,runpy,faulthandler\nfault=open('/run/pineadesk/qa-stack','w')\nfaulthandler.enable(file=fault)\nsys.path.insert(0,"
        + repr(str(APP))
        + ")\nfrom shell_under_test import run\n"
        "test=runpy.run_path(" + repr(str(Path(__file__).resolve())) + ")['batch']\n"
        "try:run(lambda h:test(h,"
        + repr(plan)
        + "))\nexcept Exception:\n import traceback\n traceback.print_exc(file=fault)\n raise\nfinally:\n faulthandler.disable()\n fault.close()\n"
    ).encode()
    assert not copy.exists() and not TICKET.exists()
    with maintenance():
        LOG.unlink(missing_ok=True)
        prev = idle()
        install(copy, data)
        try:
            install(entry, wrapper)
            assert idle() == prev
            os.kill(prev[0], signal.SIGINT)
            active = wait_home(prev)
        finally:
            if entry.read_bytes() == wrapper:
                install(entry, data)
            copy.unlink(missing_ok=True)
        assert idle() == active and entry.read_bytes() == data
        before = counts()
        assert before > 0 and lamp() > 0
        end = time.monotonic() + 10 + len(plan) * 18
        rows = dark = gaps = trials = 0
        with DEVICE_OPEN() as fd:
            assert not pressed(fd.fileno())
            TICKET.write_text(str(active[0]))
            try:
                while time.monotonic() < end:
                    frame = counts()
                    if frame <= 0 or frame < before:
                        gaps += 1
                    if lamp() <= 0:
                        dark += 1
                    trials += 1
                    before = frame
                    assert Path("/proc", str(active[0])).is_dir() and not PENDING.exists()
                    if LOG.exists():
                        lines = LOG.read_text().splitlines()
                        for line in lines[rows:]:
                            print(line, flush=True)
                        rows = len(lines)
                        if rows and lines[-1].startswith(("PASS", "FAIL")):
                            break
                    time.sleep(0.042)
                else:
                    raise TimeoutError("Did not complete previews")
            finally:
                TICKET.unlink(missing_ok=True)
        print("samples", trials, "PWM off", dark, "VO gaps", gaps, flush=True)
        assert lines[-1] == "PASS " + str(len(plan)) and idle() == active and not dark and not gaps


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) < 2 or sys.argv[1] != "--idle-previews":
        raise SystemExit("use --idle-previews [app:edge ...]")
    plan = [tuple(pair.split(":")) for pair in sys.argv[2:]] or [
        (app, tuple(PATHS)[i % 4]) for i, app in enumerate(APPS)
    ]
    assert all(app in APPS and edge in PATHS for app, edge in plan)
    exercise(plan)
