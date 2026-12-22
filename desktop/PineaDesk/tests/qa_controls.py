"""Paired-board check of the two live sliders and mute. No audio or screenshots.

Run python3 -IBu tests/qa_controls.py --idle [home settings minicpm_go benchmark].
The default tests all four. Use only when the desktop is free. Change levels
only through a fully open sheet. Restore them before leaving each foreground.
"""

from pathlib import Path
import os
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from qa_resume import BACK, HOME, ICONS, PULL, UP, check, clock, owner

CASES = (HOME, "settings", "minicpm_go", "benchmark")


def speaker():
    out = subprocess.check_output(
        ["amixer", "-c0", "cget", "name=Pinea Speaker"], timeout=1, text=True
    )
    values = re.findall(r"^\s*:\s*values=(\d+)\s*$", out, re.MULTILINE)
    check(
        len(values) == 1 and int(values[0]) <= 100 and "min=0,max=100" in out,
        "Expected a single 0..100 playback control",
    )
    return int(values[0])


def position(value, low):
    check(low <= value <= 100, "Level outside the slider range")
    return 169 + round((value - low) * 335 / (100 - low))


def exercise(cases):
    check(sys.platform == "linux" and os.getuid() == 0 and __debug__, "Use the paired board")
    sys.path.insert(0, str(ROOT / "tools"))
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call, PWM
    from gestures import DEVICE, path_for, dispatch, verify, pressed
    from session import SDK_ROOT, verified, verified_port, sdk_ready
    from registry import list_apps
    from desktop_ui import Desktop
    from idle_display import counters

    # DisplayAx sets duty = percentage * disp_max_backlight / 100.
    board = dict(
        line.split("=", 1) for line in Path("/boot/board").read_text().splitlines() if "=" in line
    )
    period = int((PWM / "period").read_text())
    maximum = float(board["disp_max_backlight"])
    check(
        board.get("id") == "maixcam2" and period == 100000 and 0 < maximum <= 100,
        "Unexpected backlight configuration",
    )
    unit = maximum * period / 10000

    def light():
        return round(lamp() / unit)

    with maintenance(), open(DEVICE, "r+b", buffering=0) as screen:
        fd = screen.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        check(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(), "Wrong renderer"
        )
        prefix = f"{pid} "
        page = STATE / "qa-page"
        current = HOME
        first_pwm = lamp()
        first = (light(), speaker())
        check(
            10 <= first[0] <= 100 and abs(first_pwm - first[0] * unit) <= 1,
            "Initial PWM cannot be restored exactly via the slider",
        )
        print(
            "initial brightness, volume", first, "PWM", first_pwm, "per percent", unit, flush=True
        )

        def sample():
            label = state()
            check(
                label.startswith(prefix)
                and (STATE / "buddy-pause").exists()
                and not BUSY.exists()
                and not PENDING.exists(),
                "Foreground activity",
            )
            check(lamp() > 0 and counts() > 0, "Backlight or display interrupted")
            return label[len(prefix) :]

        def guard():
            check(
                only("pinea_desk") == token
                and not remaining()
                and not pressed(fd)
                and sample() == current,
                "User active or foreground changed",
            )
            check(
                not any(job["state"] == "running" for job in call("background")["jobs"]),
                "Background job",
            )
            if current == "settings" or current.startswith("shade "):
                check(counters(pid)[4] == 480, "Sheet not fully open")

        def issue(row, dst, settle=0.15, loading=None, watch=None):
            nonlocal current
            guard()
            allowed = {current, dst}
            if loading:
                allowed.add("loading " + loading)
            if dst == HOME:
                allowed.add("returning")
            points = path_for(row)
            samples = []
            before = counters(pid)[2]
            index = 0

            def observe():
                nonlocal index
                index += 1
                check(pressed(fd), "Contact interrupted")
                if watch and index in (4, 8, 12, 15):
                    # Deliberately sample before dispatch() sends finger-up.
                    samples.append(watch())

            dispatch(
                fd, points, 0.12 if len(row) == 2 else 0.36, lambda: sample() == current, observe
            )
            released = clock()
            arrived = None
            while True:
                label = sample()
                check(not pressed(fd) and label in allowed, "Unexpected state after " + current)
                if label == dst:
                    arrived = arrived or clock()
                    if clock() - arrived >= settle:
                        break
                else:
                    check(arrived is None, "Left " + dst)
                check(clock() - released < 5, "Timed out waiting for " + dst)
                time.sleep(0.025)
            current = dst
            _, _, flips, _, rows = counters(pid)
            check(
                rows == (480 if dst == "settings" or dst.startswith("shade ") else 0),
                "Wrong panel height",
            )
            if watch:
                check(flips > before + 1, "No intermediate slider redraw")
                print("  held", watch.__name__, samples, "plane flips", flips - before, flush=True)
            return samples

        def launch(name):
            check(current == HOME and page.read_text().strip() == f"{pid} 0", "Wrong page")
            apps = list_apps()
            check([a["id"] for a in apps[:4]] == list(ICONS), "Changed registry")
            ui = Desktop()
            for index, item in enumerate(apps[:8]):
                ui._tile(None, item, index)
            check(ui.target_at(*ICONS[name]) == name, "Tile moved")
            check(verified_port(name) if name == "settings" else verified(name), "Unverified app")
            check(name == "minicpm_go" or sdk_ready(name), "Missing Rust entry")
            target = "system settings" if name == "settings" else "active " + name
            issue(ICONS[name], target, 0.65, loading=name)
            if name == "settings":
                issue((95, 122), target, 0.4)  # Read-only device information.
            return target

        def levels(light_value, volume):
            actual = (light(), speaker())
            check(
                actual == (light_value, volume),
                f"Expected {(light_value, volume)}, got {actual} in {current}",
            )

        def restore(panel):
            # Restore by touch so the hardware and renderer agree. Never send
            # these taps to the application or after a user takes the screen.
            check(current == panel, "Left sheet before restore")
            guard()
            if speaker() != first[1]:
                issue((position(first[1], 0), 182), panel)
            if light() != first[0]:
                issue((position(first[0], 10), 103), panel)
            levels(*first)
            check(abs(lamp() - first_pwm) <= 1, "PWM not restored")

        stamp = page.stat().st_mtime_ns if page.is_file() else None
        issue(UP, HOME, 0.45)
        check(
            page.stat().st_mtime_ns != stamp and page.read_text().strip() == f"{pid} 0",
            "No fresh first page",
        )
        for name in cases:
            start = clock()
            active = HOME if name == HOME else launch(name)
            panel = "settings" if name == HOME else "shade " + name
            library = (
                str((SDK_ROOT / name / "libapp.so").resolve(strict=True))
                if name in ("settings", "benchmark")
                else None
            )

            def identity():
                return only("pinea_desk") if name == HOME else owner(pid, name, library)

            original = identity()
            check(original, "Missing app")
            levels(*first)
            issue(PULL, panel, 0.24)
            check(identity() == original, "Changed foreground on pull")
            try:
                issue((319, 107), panel)
                levels(50, first[1])
                mid = issue((319, 107, 448, 107), panel, watch=light)
                check(any(50 < value < 85 for value in mid), "Brightness only changed on lift")
                levels(85, first[1])
                issue((251, 185), panel)
                levels(85, 24)
                mid = issue((251, 185, 386, 184), panel, watch=speaker)
                check(any(24 < value < 65 for value in mid), "Volume only changed on lift")
                levels(85, 65)
                issue((50, 183), panel)
                levels(85, 0)
                issue((50, 183), panel)
                levels(85, 65)
            finally:
                restore(panel)
            issue(UP, active, 0.24)
            check(identity() == original, "App restarted or remapped")
            levels(*first)
            if name == "settings":
                issue(BACK, active, 0.3)  # Must pop just the nested page.
                check(identity() == original, "Lost the nested Settings page")
            if name != HOME:
                issue(UP, HOME, 0.3)
            levels(*first)
            print(
                "PASS",
                name,
                "live brightness, live volume, mute, restored",
                first,
                "app PID",
                original[0],
                "seconds",
                round(clock() - start, 2),
                flush=True,
            )
        check(idle() == token and current == HOME, "Desktop changed")


if __name__ == "__main__":
    args = sys.argv[1:]
    if (
        args[:1] != ["--idle"]
        or len(set(args)) != len(args)
        or any(name not in CASES for name in args[1:])
    ):
        raise SystemExit("Use --idle [home settings minicpm_go benchmark]")
    exercise(args[1:] or CASES)
