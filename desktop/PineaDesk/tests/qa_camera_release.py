"""Opt-in camera release and immediate desktop input. Counters only, no captures."""

import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
from qa_resume import UP, ICONS, owner, vin_rate, check, clock


def capture_count():
    try:
        row = (
            Path("/proc/ax_proc/vin/statistics")
            .read_text()
            .split("[ITP]")[1]
            .strip()
            .splitlines()[1]
        )
        return int(row.split()[2])
    except (OSError, ValueError, IndexError):
        return None


def session_pss(pid):
    p = Path("/proc", str(pid))
    children = []
    for ent in Path("/proc").glob("[0-9]*"):
        try:
            row = (ent / "stat").read_text().rsplit(") ", 1)[1].split()
            if row[1] == str(pid) and row[0] != "Z":
                children.append(ent.name)
        except (OSError, IndexError):
            continue

    def pss(proc):
        try:
            path = proc / "smaps_rollup"
            with (path if path.exists() else proc / "smaps").open() as f:
                return sum(int(line.split()[1]) for line in f if line.startswith("Pss:"))
        except OSError:
            return 0

    return [pss(p), *[pss(Path("/proc", n)) for n in children]]


def exercise(profile=False, rounds=0, cancel=False, expiry=False):
    check(sys.platform == "linux" and os.getuid() == 0 and __debug__, "Use the paired board")
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call
    from gestures import DEVICE, path_for, dispatch, verify, pressed
    from session import SDK_ROOT, verified, sdk_ready
    from registry import list_apps
    from desktop_ui import Desktop

    with maintenance(), open(DEVICE, "r+b", buffering=0) as screen:
        fd = screen.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        prefix = f"{pid} "
        check(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(), "Wrong renderer"
        )
        lib = str((SDK_ROOT / "camera/libapp.so").resolve(strict=True))
        pg = STATE / "qa-page"
        apps = list_apps()
        check(len(apps) > 8 and [a["id"] for a in apps[:4]] == list(ICONS), "Unexpected page")
        check(verified("camera") and sdk_ready("camera"), "Unverified camera")
        ui = Desktop()
        ui.page = 0
        ui.pages = 2
        ui.has_go = True
        for i, item in enumerate(apps[:8]):
            ui._tile(None, item, i)
        ui._footer(None)
        NEXT = (585, 430)
        CAM = ICONS["camera"]
        check(ui.target_at(*CAM) == "camera" and ui.target_at(*NEXT) == "@next", "Tile moved")
        active = "active camera"
        old = None
        primary = 0
        tap = 0.0

        def sample():
            nonlocal primary
            check(
                not BUSY.exists() and not PENDING.exists() and (STATE / "buddy-pause").exists(),
                "Activity",
            )
            label = state()
            check(label.startswith(prefix), "Renderer changed")
            n = counts()
            check(n >= primary and n > 0 and lamp() > 0, "Display interrupted")
            primary = n
            return label[len(prefix) :]

        def idle_sample():
            check(not pressed(fd), "User active")
            return sample()

        def page(number):
            return pg.is_file() and pg.read_text().strip() == f"{pid} {number}"

        def issue(src, row, dst, index=None):
            nonlocal tap
            # Check the exact idle surface before every bounded event. All
            # taps are on home. Every contact on the preview starts at its edge.
            check(only("pinea_desk") == token and not remaining(), "Owner or task changed")
            if len(row) == 2:
                check(src == "home" and page(0), "Unexpected tap surface")
                check(
                    not any(j["state"] == "running" for j in call("background")["jobs"]),
                    "Background job",
                )
                check([a["id"] for a in list_apps()[:4]] == list(ICONS), "Registry changed")
            if src == active:
                check(owner(pid, "camera", lib) == old, "Preview owner changed")
            check(idle_sample() == src, "Wrong source")
            stamp = pg.stat().st_mtime_ns if pg.is_file() else None
            n = primary
            started = clock()
            previous = old is not None and Path("/proc", str(old[0])).exists()
            dispatch(
                fd,
                path_for(row),
                0.145 if len(row) == 2 else 0.30,
                lambda: sample() == src,
                lambda: check(pressed(fd), "Contact interrupted"),
            )
            released = clock()
            if row == CAM:
                tap = released
            allowed = {src, dst}
            if dst == active:
                allowed.add("loading camera")
            if src == active:
                allowed.add("returning")
            while True:
                label = idle_sample()
                check(label in allowed, "Unexpected transition")
                if (
                    label == dst
                    and primary > n
                    and (index is None or (page(index) and pg.stat().st_mtime_ns != stamp))
                ):
                    break
                check(clock() - released < 8, "No visible response or wrong page")
                time.sleep(0.012)
            now = clock()
            print(
                "cancel"
                if src == dst == active
                else "page"
                if row == NEXT
                else "open"
                if row == CAM
                else "home",
                "ms_after_lift",
                round(1000 * (now - released)),
                "frames",
                primary - n,
                "old_alive_at_press",
                int(previous),
                flush=True,
            )
            return started, now

        def preview():
            nonlocal old
            active_at = clock()
            if old is not None:
                check(not Path("/proc", str(old[0])).exists(), "Previous camera still alive")
            old = owner(pid, "camera", lib)
            if rounds:
                first = seen = seq = 0
                since = primary
                previous = None
                while True:
                    check(idle_sample() == active, "Preview ended")
                    now = clock()
                    if not first:
                        count = capture_count()
                        if count and previous is not None and count > previous:
                            first = now
                            seq = primary
                        previous = count
                    if first and primary > seq and not seen:
                        seen = now
                    if now - active_at >= 3.2 and seen and vin_rate() > 0:
                        break
                    check(now - active_at < 7, "No advancing capture and display counters")
                    time.sleep(0.015 if not seen else 0.05)
                mem = session_pss(pid)
                print(
                    "observed_ms app vin_moving next_vo",
                    *[round((t - tap) * 1000) for t in (active_at, first, seen)],
                    "vo_frames",
                    primary - since,
                    "pss_total_kib",
                    sum(mem),
                    "parts",
                    mem,
                    flush=True,
                )
                check(owner(pid, "camera", lib) == old, "Preview changed")
                return
            start = clock()
            n = primary
            while True:
                check(idle_sample() == active, "Preview ended")
                if clock() - start > 0.95 and primary - n >= 5 and vin_rate() > 0:
                    break
                check(clock() - start < 7, "Preview stalled")
                time.sleep(0.06)
            check(owner(pid, "camera", lib) == old, "Preview changed")
            print(
                "camera_pid",
                old[0],
                "preview_ms",
                round(1000 * (clock() - start)),
                "frames",
                primary - n,
                flush=True,
            )

        def back():
            _, home = issue(active, UP, "home", 0)
            return home

        print("renderer_pid", pid, flush=True)
        time.sleep(0.65)
        issue("home", UP, "home", 0)
        time.sleep(0.20)
        issue("home", CAM, active)
        preview()
        if rounds:
            if cancel:
                # 42 px cancels the bottom edge without delivering a tap.
                # Only test while this script still owns the new preview.
                before = len(session_pss(pid))
                check(before == 2, "Unexpected children before cancelled gesture")
                issue(active, (306, 469, 306, 427), active)
                start = clock()
                sizes = []
                while clock() - start < 4.3:
                    check(idle_sample() == active, "Camera not preserved")
                    if not sizes or clock() - start >= len(sizes) * 0.35:
                        sizes.append(len(session_pss(pid)))
                    time.sleep(0.04)
                same = owner(pid, "camera", lib) == old and vin_rate() > 0
                print("cancel same_camera", same, "render_group_sizes", sizes, flush=True)
                check(same, "Preview lost on cancelled edge")
            for _ in range(rounds):
                home = back()
                press, opened = issue("home", CAM, active)
                print("home_to_press_ms", round((press - home) * 1000), flush=True)
                preview()
            expire_ok = True
            if expiry:
                group = session_pss(pid)
                start = clock()
                marks = [len(group)]
                while clock() - start < 3.55:
                    check(idle_sample() == active, "Changed preview")
                    if (clock() - start) >= len(marks) * 0.42:
                        marks.append(len(session_pss(pid)))
                    time.sleep(0.045)
                after = session_pss(pid)
                expire_ok = (
                    owner(pid, "camera", lib) == old
                    and vin_rate() > 0
                    and max(marks) == 3
                    and marks[-2:] == [2, 2]
                    and len(after) == 2
                )
                print("burst expiry", marks, "PSS KiB before", group, "after", after, flush=True)
            home = back()
            while Path("/proc", str(old[0])).exists():
                check(clock() - home < 7 and idle_sample() == "home", "Unfinished camera")
                time.sleep(0.025)
            check(idle() == token and page(0) and idle_sample() == "home", "Not on first page")
            if cancel:
                check(max(sizes) == 3 and sizes[-2:] == [2, 2], "Preload missing or still live")
            check(expire_ok, "Repeated-open preload or expiry failed")
            print("PASS preview counter rounds", rounds, flush=True)
            return
        if profile:
            # Compare teardown after a fully settled preview against very
            # short visits. Only process counters, never pixels or paths.
            start = clock()
            while clock() - start < 10:
                check(idle_sample() == active, "Unexpected foreground")
                time.sleep(0.07)
            home = back()
            proc = Path("/proc", str(old[0]))
            previous = None
            while proc.exists():
                check(clock() - home < 7 and idle_sample() == "home", "Camera failed to exit")
                try:
                    stat = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
                    if stat[19] != old[1]:
                        break
                    threads = len(list((proc / "task").iterdir()))
                    marker = (threads, stat[0], (proc / "wchan").read_text().strip()[:52])
                except (FileNotFoundError, ProcessLookupError):
                    break
                if previous != marker:
                    print("cleanup_ms", round(1000 * (clock() - home)), *marker, flush=True)
                    previous = marker
                time.sleep(0.04)
            elapsed = round((clock() - home) * 1000)
            check(idle() == token and idle_sample() == "home", "Foreground changed")
            print("PASS settled release after home ms", elapsed)
            return
        home = back()
        start, done = issue("home", NEXT, "home", 1)
        print(
            "home_to_next_press_ms",
            round((start - home) * 1000),
            "home_to_page1_ms",
            round((done - home) * 1000),
            flush=True,
        )
        time.sleep(0.20)
        issue("home", UP, "home", 0)
        time.sleep(0.20)
        issue("home", CAM, active)
        preview()
        home = back()
        start, done = issue("home", CAM, active)
        print(
            "home_to_reopen_press_ms",
            round((start - home) * 1000),
            "home_to_new_app_ms",
            round((done - home) * 1000),
            flush=True,
        )
        preview()
        home = back()
        while Path("/proc", str(old[0])).exists():
            check(clock() - home < 7 and idle_sample() == "home", "Camera failed to exit")
            time.sleep(0.025)
        # idle() intentionally waits for a full quiet period. Exclude that check.
        elapsed = round((clock() - home) * 1000)
        check(idle() == token and page(0) and idle_sample() == "home", "Not on first page")
        print("PASS renderer_pid", pid, "last_release_after_home_ms", elapsed, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--idle-camera", "--expiry"]:
        exercise(rounds=1, expiry=True)
        raise SystemExit(0)
    if sys.argv[1:] == ["--idle-camera", "--cancel"]:
        exercise(rounds=1, cancel=True)
        raise SystemExit(0)
    if sys.argv[1:] == ["--idle-camera", "--timed"]:
        exercise(rounds=3)
        raise SystemExit(0)
    if sys.argv[1:] not in (["--idle-camera"], ["--idle-camera", "--profile"]):
        raise SystemExit("use --idle-camera [--profile | --timed | --cancel | --expiry]")
    exercise("--profile" in sys.argv)
