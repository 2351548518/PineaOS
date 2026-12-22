"""On-device control-centre regression. No pixels, audio, text or model calls.

--idle runs home, Go, benchmark selector and device information.
--idle-camera runs only the camera preview. --idle-all includes both suites.
--idle <name> ... selects non-camera tests individually.
--idle-settings measures the static settings grid and a read-only display visit.
"""

from pathlib import Path
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
ICONS = {
    "minicpm_go": (89, 188),
    "benchmark": (238, 172),
    "settings": (397, 174),
    "camera": (552, 170),
}
HOME = "home"
PULL = (330, 9, 332, 182)
CANCEL = (330, 9, 330, 48)
UP = (306, 469, 306, 298)
BACK = (6, 249, 173, 250)
DISMISS = (UP, UP, BACK)
clock = time.monotonic


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def select(args):
    default = [HOME, "minicpm_go", "benchmark", "settings"]
    if args == ["--idle-camera"]:
        return ["camera"]
    if args == ["--idle-all"]:
        return [*default, "camera"]
    if (
        args[:1] == ["--idle"]
        and len(set(args)) == len(args)
        and all(n in default for n in args[1:])
    ):
        return args[1:] or default
    raise SystemExit(
        "Use --idle [home minicpm_go benchmark settings], --idle-panel, --idle-camera or --idle-all"
    )


def owner(root_pid, name, library):
    """Identify the same process, executable mapping and shared frame across a pull.

    Settings runs inside the renderer. A warm Python worker keeps @idle in argv,
    so identify an active managed child by parent, working directory and memfd.
    No frame contents or command arguments are read.
    """
    root = Path("/proc", str(root_pid))
    matches = []
    for proc in [root] if name == "settings" else Path("/proc").glob("[0-9]*"):
        if proc == root and name != "settings":
            continue
        try:
            fields = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
            if fields[0] in ("Z", "X"):
                continue
            if proc != root and (
                fields[1] != str(root_pid) or os.readlink(proc / "cwd") != "/maixapp/apps/" + name
            ):
                continue
            shared = code = None
            with (proc / "maps").open(encoding="utf8", errors="replace") as f:
                for line in f:
                    cols = line.split(None, 5)
                    if len(cols) != 6:
                        continue
                    path = cols[5].strip()
                    if library and path == library and "x" in cols[1]:
                        code = tuple(cols[:5])
                    if "memfd:pineadesk-frame" in path and "w" in cols[1]:
                        shared = tuple(cols[:5])
            if library and code is None:
                continue
            if proc != root and not shared:
                continue
            matches.append((int(proc.name), fields[19], code, shared if proc != root else None))
        except (OSError, IndexError):
            continue
    check(len(matches) == 1, "Missing or ambiguous " + name + " process/mapping")
    return matches[0]


def vin_rate():
    try:
        data = Path("/proc/ax_proc/vin/statistics").read_text()
        return float(data.split("[ITP]")[1].strip().splitlines()[1].split()[5])
    except (IndexError, OSError, ValueError):
        return -1


def camera_activity(worker):
    """Read only process scheduling counters from this camera session."""
    proc = Path("/proc", str(worker[0]))
    fields = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
    check(fields[19] == worker[1], "Camera replaced")
    return int(fields[11]) + int(fields[12])


def frame_count(path, pid, worker):
    try:
        parts = path.read_text("ascii").split()
    except FileNotFoundError:
        return None
    if len(parts) != 3 or parts[:2] != [str(pid), str(worker[0])]:
        return None
    return int(parts[2])


def exercise(cases, measure_panel=False, measure_settings=False):
    check(sys.platform == "linux" and os.getuid() == 0 and __debug__, "Use the paired board")
    sys.path[:0] = [str(ROOT / "tools")]
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call
    from gestures import DEVICE, path_for, dispatch, verify, pressed
    from session import SDK_ROOT, verified, verified_port, sdk_ready
    from registry import list_apps
    from desktop_ui import Desktop

    with maintenance(), open(DEVICE, "r+b", buffering=0) as screen:
        fd = screen.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        check(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(), "Wrong renderer"
        )
        prefix = f"{pid} "
        pg = STATE / "qa-page"
        current = HOME
        display_checks = last = 0
        from idle_display import counters

        first_plane = counters(pid)[2]
        primary = 0

        def sample():
            nonlocal display_checks, last, primary
            check(
                not BUSY.exists() and not PENDING.exists() and (STATE / "buddy-pause").exists(),
                "New activity",
            )
            n = counts()
            check(n > 0 and n >= primary and lamp() > 0, "Display layer or backlight interrupted")
            primary = n
            flips = counters(pid)[2]
            check(n + flips >= last, "Display counter reset")
            last = n + flips
            display_checks += 1
            label = state()
            check(label.startswith(prefix), "Renderer changed")
            return label[len(prefix) :]

        def stable(duration):
            end = clock() + duration
            while True:
                check(not pressed(fd), "Physical contact")
                check(sample() == current, "Unexpected state after " + current)
                if clock() >= end:
                    return
                time.sleep(0.035)

        def panel_stat():
            p = Path("/proc", str(pid))
            vo = next(
                x
                for x in (p / "task").iterdir()
                if (x / "comm").read_text().strip() == "vo0-thread"
            )
            sched = list(map(int, (vo / "schedstat").read_text().split()))
            ticks = (p / "stat").read_text().rsplit(")", 1)[1].split()
            return (
                clock(),
                (int(ticks[11]) + int(ticks[12])) / os.sysconf("SC_CLK_TCK"),
                sched[0] * 1e-9,
                sched[2],
                counters(pid)[2],
            )

        def issue(row, dst, settle=0.34, loading=None):
            nonlocal current
            check(only("pinea_desk") == token and not remaining(), "Owner or task changed")
            if len(row) == 2:
                check(
                    not any(j["state"] == "running" for j in call("background")["jobs"]),
                    "Background job",
                )
            check(sample() == current and not pressed(fd), "User active")
            before = last
            old_flips = counters(pid)[2]
            allowed = {current, dst}
            if loading:
                allowed.add("loading " + loading)
            if dst == HOME and current != HOME:
                allowed.add("returning")
            dispatch(
                fd,
                path_for(row),
                0.15 if len(row) == 2 else 0.36,
                lambda: sample() == current,
                lambda: check(pressed(fd), "Contact interrupted"),
            )
            released = clock()
            exit_trace = current == "active camera" and dst == HOME
            if exit_trace:
                worker = Path("/proc", str(original[0]), "stat")
                changes = []
                gone = None
                marker = primary
            while True:
                check(not pressed(fd), "User active")
                label = sample()
                if exit_trace:
                    at = round(1000 * (clock() - released))
                    if primary != marker:
                        changes.append((at, primary - marker))
                        marker = primary
                    if gone is None and not worker.exists():
                        gone = at
                check(label in allowed, "Unexpected transition from " + current + " to " + label)
                if label == dst:
                    break
                check(clock() - released < 7, "Timed out waiting for " + dst)
                time.sleep(0.024)
            delay = round(1000 * (clock() - released))
            if exit_trace:
                print(
                    "camera after release ms, worker gone",
                    gone,
                    "home",
                    delay,
                    "VO changes",
                    changes,
                    flush=True,
                )
            src, current = current, dst
            stable(settle)
            if src != dst or row == CANCEL or row in ((172, 113), (95, 122), BACK):
                check(last > before, "No visible response in " + src)
            flips = counters(pid)[2] - old_flips
            if flips:
                rows = counters(pid)[4]
                status = Path("/proc/ax_proc/vo/display_status").read_text()
                check("V0+G" in status and "AR24" in status, "Graphics plane lost")
                pan = Path("/sys/class/graphics/fb0/pan").read_text().strip()
                if dst.startswith("shade ") or dst == "settings":
                    check(rows == 480 and pan in ("0,0", "0,640"), "Missing panel")
                else:
                    check(rows == 0 and pan == "0,0", "Residual panel")
            print(
                src,
                "->",
                dst,
                "after_lift_ms",
                delay,
                "VO submissions",
                last - before - flips,
                "plane flips",
                flips,
                flush=True,
            )

        def preview(cold=False):
            # Camera reports the app UI before the sensor is streaming. Wait
            # for the driver's first positive FPS report on cold startup only.
            if cold:
                t = clock()
                while vin_rate() <= 0 and clock() - t < 6:
                    stable(0.15)
                print("camera initial VIN wait ms", round(1000 * (clock() - t)), flush=True)
            start = last
            stable(0.75)
            hz = vin_rate()
            check(hz > 0 and last - start >= 4, f"Camera stalled VIN {hz} VO {last - start}")
            print("camera VIN Hz", hz, "VO submissions in 750 ms", last - start, flush=True)

        def covered(worker):
            # The controller should not paint through the opaque panel. Count
            # incoming frames, not scanouts. Also check VIN and worker progress.
            path = STATE / "qa-shade-frames"
            start = clock()
            initial = frame_count(path, pid, worker)
            while initial is None and clock() - start < 0.55:
                stable(0.09)
                initial = frame_count(path, pid, worker)
            ticks = camera_activity(worker)
            hz = []
            samples = []
            for _ in range(3):
                stable(0.45)
                hz.append(vin_rate())
                samples.append(frame_count(path, pid, worker))
            delta = camera_activity(worker) - ticks
            check(min(hz) > 0 and delta > 0, "Camera VIN or process stalled behind panel")
            check(
                initial is not None and all(n is not None for n in samples),
                "Missing camera frame counter",
            )
            frames = samples[-1] - initial
            check(
                initial < samples[0] < samples[1] < samples[2] and frames >= 3,
                "No continuous incoming camera frames under panel",
            )
            print(
                "covered camera VIN Hz",
                hz,
                "CPU ticks",
                delta,
                "received frames",
                frames,
                flush=True,
            )

        def launch(name):
            check(current == HOME and pg.read_text().strip() == f"{pid} 0", "Wrong page")
            apps = list_apps()
            check([a["id"] for a in apps[:4]] == list(ICONS), "Changed registry")
            ui = Desktop()
            for i, item in enumerate(apps[:8]):
                ui._tile(None, item, i)
            check(ui.target_at(*ICONS[name]) == name, "Tile moved")
            check(verified_port(name) if name == "settings" else verified(name), "Unverified app")
            if name != "minicpm_go":
                check(sdk_ready(name), "Rust entry unavailable")
            label = "system settings" if name == "settings" else "active " + name
            issue(ICONS[name], label, 2.1 if name == "camera" else 0.75, loading=name)
            return label

        print("renderer", pid, "tests", *cases, flush=True)
        stable(0.65)
        initial = pg.stat().st_mtime_ns if pg.is_file() else None
        issue(UP, HOME, 0.55)
        check(
            pg.stat().st_mtime_ns != initial and pg.read_text().strip() == f"{pid} 0",
            "No fresh first page",
        )
        for name in cases:
            if name == HOME:
                issue(CANCEL, HOME)
                for dismiss in DISMISS:
                    issue(PULL, "settings")
                    if measure_panel:
                        a = panel_stat()
                        stable(7.1)
                        b = panel_stat()
                        dt = b[0] - a[0]
                        print(
                            "static panel desktop_pct vo_pct schedules_per_sec flips",
                            round((b[1] - a[1]) * 100 / dt, 2),
                            round((b[2] - a[2]) * 100 / dt, 3),
                            round((b[3] - a[3]) / dt, 1),
                            b[4] - a[4],
                            flush=True,
                        )
                    issue(dismiss, HOME)
                continue
            active = launch(name)
            shade = "shade " + name
            lib = (
                None
                if name == "minicpm_go"
                else str((SDK_ROOT / name / "libapp.so").resolve(strict=True))
            )
            original = owner(pid, name, lib)

            def same():
                check(
                    only("pinea_desk") == token and owner(pid, name, lib) == original,
                    "App restarted or remapped",
                )

            if name == "settings" and measure_settings:
                stable(1.0)
                a = panel_stat()
                stable(6.0)
                b = panel_stat()
                dt = b[0] - a[0]
                print(
                    "static settings desktop_pct vo_pct vo_schedules_per_sec",
                    round((b[1] - a[1]) * 100 / dt, 3),
                    round((b[2] - a[2]) * 100 / dt, 3),
                    round((b[3] - a[3]) / dt, 1),
                    flush=True,
                )
                # Display tile only. No brightness control, media or network.
                original_lamp = lamp()
                issue((474, 122), active, 0.65)
                same()
                issue(BACK, active)
                same()
                check(lamp() == original_lamp, "Changed backlight")
                issue(UP, HOME, 0.65)
                continue

            if name == "settings":
                issue((95, 122), active, 0.6)  # read-only Device information
            if name == "benchmark":
                issue((172, 113), active)  # switch selector only
            if name == "camera":
                preview(cold=True)
            issue(CANCEL, active)
            same()
            # No taps in the camera. Keep all gestures on the reserved edges.
            for dismiss in DISMISS:
                issue(PULL, shade)
                same()
                if name == "camera":
                    covered(original)
                issue(dismiss, active)
                same()
                if name == "camera":
                    preview()
            if name == "settings":
                # The built-in quick panel button must preserve the same nested
                # page too. One back must pop Device info and leave Settings open.
                issue((535, 50), shade)
                same()
                issue(UP, active)
                same()
                issue(BACK, active)
                same()
            print("preserved", name, "pid", original[0], "birth", original[1], flush=True)
            issue(UP, HOME)
        check(idle() == token and current == HOME, "Changed session")
        print(
            "PASS",
            len(cases),
            "cases",
            display_checks,
            "display checks, home; plane flips",
            counters(pid)[2] - first_plane,
            flush=True,
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--idle-panel"]:
        exercise([HOME], True)
    elif sys.argv[1:] == ["--idle-settings"]:
        exercise(["settings"], measure_settings=True)
    else:
        exercise(select(sys.argv[1:]))
