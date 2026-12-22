"""Paired board, idle only. Local vision counters, no frame reads or saved media.

All taps are on verified home tiles. The only input inside a live preview is
the bottom system gesture. No inference output, user content or app logs.
"""

from pathlib import Path
import os
import sys
from time import monotonic as clock, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
from qa_resume import owner, check, vin_rate, UP, ICONS
from qa_back import pinned
from qa_camera_release import capture_count
from idle_display import counters

LIBS = {
    "detector": "af3d8fab6884986ab0124e223cdd708ba5c30a5d799af113f392b9661135677e",
    "hand_landmarks": "18133aed1bcf3bde3bd3cb03908f4a08322647a4ad6098549c35243f7be77d98",
    "classifier": "12453d8ae19029f988146f9be39a5b1f0820d90f3c3d65717688af2b0b8ccc4f",
}


def exercise(settled=False):
    check(__debug__ and sys.platform == "linux" and os.getuid() == 0, "Use the paired board")
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call
    from gestures import DEVICE, path_for, dispatch, verify, pressed
    from session import SDK_ROOT, capture_client, managed_python, sdk_ready
    from registry import list_apps
    from desktop_ui import Desktop, PAGE_SIZE

    def library(name):
        check(
            name in LIBS and capture_client(name) and managed_python(name) and sdk_ready(name),
            "Unverified application",
        )
        root = SDK_ROOT.resolve(strict=True)
        check(
            root.parent == SDK_ROOT.parent and root.name.startswith("rust-"), "Changed SDK release"
        )
        lib = root / name / "libapp.so"
        pinned(lib, LIBS[name])
        return str(lib)

    apps = list_apps()
    ids = [a["id"] for a in apps]
    check(PAGE_SIZE == 8 and ids[:4] == list(ICONS) and set(LIBS) <= set(ids), "Unexpected desktop")
    libs = {name: library(name) for name in LIBS}
    pages = {name: ids.index(name) // PAGE_SIZE for name in LIBS}
    cases = sorted(LIBS, key=ids.index)
    # Include an immediate reopen when no two reviewed tiles share a page.
    if len(set(pages.values())) == len(cases):
        cases.insert(1, cases[0])
    with maintenance(), open(DEVICE, "r+b", buffering=0) as dev:
        fd = dev.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        check(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(), "Wrong renderer"
        )
        prefix = f"{pid} "
        pg = STATE / "qa-page"
        current = "home"
        page = None
        identity = retiring = None
        primary = shown = samples = 0
        last_home = None

        def observe_exit():
            nonlocal retiring
            if not retiring:
                return
            name, who, home = retiring
            try:
                fields = Path("/proc", str(who[0]), "stat").read_text().rsplit(") ", 1)[1].split()
                if fields[19] == who[1]:
                    return
            except (FileNotFoundError, ProcessLookupError):
                pass
            print(name, "reaped_by_ms_after_home", round((clock() - home) * 1000), flush=True)
            retiring = None

        def sample():
            nonlocal primary, shown, samples
            check(
                not BUSY.exists() and not PENDING.exists() and (STATE / "buddy-pause").exists(),
                "New activity",
            )
            n = counts()
            total = n + counters(pid)[2]
            check(n > 0 and n >= primary and total >= shown and lamp() > 0, "Display interrupted")
            primary, shown = n, total
            samples += 1
            label = state()
            check(label.startswith(prefix), "Renderer changed")
            observe_exit()
            return label[len(prefix) :]

        def at_page(index):
            return (
                pg.is_file() and not pg.is_symlink() and pg.read_text().strip() == f"{pid} {index}"
            )

        def tile(target):
            check(at_page(page), "Wrong home page")
            ui = Desktop()
            ui.page = page
            ui.pages = (len(ids) + PAGE_SIZE - 1) // PAGE_SIZE
            ui.has_go = True
            first = page * PAGE_SIZE
            for i, item in enumerate(apps[first : first + PAGE_SIZE]):
                ui._tile(None, item, i)
            ui._footer(None)
            check(target == "@next" or (target in libs and pages[target] == page), "Unexpected tap")
            hits = [rect for rect, key in ui._hits if key == target]
            check(len(hits) == 1, "Missing or ambiguous tile")
            a, b, c, d = hits[0]
            row = ((a + c) // 2, (b + d) // 2)
            check(ui.target_at(*row) == target, "Tile obscured")
            return row

        def issue(target=None):
            nonlocal current, page
            check(only("pinea_desk") == token and not remaining(), "Task or owner changed")
            check(
                not any(j["state"] == "running" for j in call("background")["jobs"]),
                "Background job",
            )
            check([a["id"] for a in list_apps()] == ids, "Registry changed")
            check(not pg.is_symlink(), "Unsafe page marker")
            stamp = pg.stat().st_mtime_ns if pg.exists() else None
            allowed = {current}
            if current == "home":
                row = UP if target is None else tile(target)
                if target in libs:
                    check(library(target) == libs[target], "Changed target")
                    dst = "active " + target
                    allowed.add("loading " + target)
                else:
                    dst = "home"
                    page = 0 if target is None else page + 1
            else:
                name = current.removeprefix("active ")
                check(
                    target is None
                    and name in libs
                    and library(name) == libs[name]
                    and owner(pid, name, libs[name]) == identity,
                    "Preview owner changed",
                )
                row, dst = UP, "home"
                allowed.add("returning")
            allowed.add(dst)
            check(not pressed(fd) and sample() == current, "Unexpected foreground or input")
            start = clock()
            old = bool(retiring)
            before = shown
            dispatch(
                fd,
                path_for(row),
                0.145 if len(row) == 2 else 0.33,
                lambda: sample() == current,
                lambda: check(pressed(fd), "Contact interrupted"),
            )
            released = clock()
            while True:
                check(not pressed(fd), "Physical input")
                label = sample()
                check(label in allowed, "Unexpected transition")
                if (
                    label == dst
                    and shown > before
                    and (dst != "home" or (at_page(page) and pg.stat().st_mtime_ns != stamp))
                ):
                    break
                check(clock() - released < 10, "No visible response")
                sleep(0.012)
            current = dst
            if target in libs:
                print(
                    target,
                    "open_ms_after_lift",
                    round(1000 * (clock() - released)),
                    "previous_alive_at_press",
                    int(old),
                    "ms_home_to_press",
                    round(1000 * (start - last_home)) if last_home else None,
                    flush=True,
                )
            return released

        print("renderer", pid, "cases", *cases, flush=True)
        sleep(0.5)
        issue()
        sleep(0.18)
        for name in cases:
            while page < pages[name]:
                issue("@next")
                sleep(0.18)
            tap = issue(name)
            check(not retiring, "Previous camera still running at first new frame")
            identity = owner(pid, name, libs[name])
            start = clock()
            baseline = primary
            first = seen = prev = None
            while clock() - start < 8:
                check(not pressed(fd) and sample() == current, "Preview or input changed")
                count = capture_count()
                if first is None and count and prev is not None and count > prev:
                    first = clock()
                    seq = primary
                prev = count
                if first and primary > seq and not seen:
                    seen = clock()
                if seen and primary - baseline >= 5 and clock() - start >= 1.5 and vin_rate() > 0:
                    break
                sleep(0.025 if not seen else 0.05)
            healthy = bool(seen and primary - baseline >= 5 and vin_rate() > 0)
            if healthy:
                print(
                    name,
                    "VIN_Hz",
                    vin_rate(),
                    "vo_frames",
                    primary - baseline,
                    "vin_moving_ms",
                    round((first - tap) * 1000),
                    "next_vo_ms",
                    round((seen - tap) * 1000),
                    flush=True,
                )
            # A stalled sensor also gets a normal exit if the app, input and
            # task checks still pass. Never force termination.
            released = issue()
            last_home = clock()
            retiring = name, identity, last_home
            observe_exit()
            print(
                name,
                "home_ms_after_lift",
                round(1000 * (last_home - released)),
                "pending_reap",
                int(bool(retiring)),
                flush=True,
            )
            check(healthy, "No advancing capture and display counters")
            if settled:
                sleep(0.40)  # Older synchronous desktop waits for a second lift.
        while retiring:
            check(
                clock() - last_home < 9 and not pressed(fd) and sample() == "home",
                "Unfinished preview",
            )
            sleep(0.015)
        if page:
            sleep(0.18)
            issue()
        check(idle() == token and at_page(0) and sample() == "home", "Not on first page")
        print("PASS sessions", len(cases), "display_checks", samples, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in (["--idle-vision"], ["--idle-vision", "--settled"]):
        raise SystemExit("use --idle-vision [--settled]")
    exercise("--settled" in sys.argv)
