"""Paired board only. Profile desktop -> control center/Go/benchmark menu -> desktop.

No display capture, app commands or business buttons. Samples are changes
of primary submissions plus overlay flips, not panel scanouts. The observation loop
drives input and VO polling from separate deadlines in the same process.
"""

from pathlib import Path
import json
import math
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
APP = Path("/maixapp/apps/pinea_desk")
clock = time.monotonic
POLL = 0.004
STEP = 0.012
N = 28
GO = "active minicpm_go"
MENU = "active benchmark"
HOME = (310, 469, 310, 330)
# Only a verified first-page home state ever receives a tap. All other actions
# are vertical swipes on the same safe edge lanes as navigation_live.py.
PATHS = (
    ("pull", "home", "settings", (330, 9, 332, 164)),
    ("close", "settings", "home", (330, 469, 328, 322)),
    ("go", "home", GO, (89, 188)),
    ("go-back", GO, "home", HOME),
    ("menu", "home", MENU, (238, 172)),
    ("menu-back", MENU, "home", (277, 468, 276, 330)),
)


def require(cond, why):
    if not cond:
        raise RuntimeError(why)


def points(path):
    if len(path) == 2:
        return [path]
    x, y, u, v = path
    return [(round(x + (u - x) * i / (N - 1)), round(y + (v - y) * i / (N - 1))) for i in range(N)]


def ms(v):
    return None if v is None else round(v * 1000, 1)


def section(changes, origin):
    """Measure gaps only between consecutive submissions within this phase."""
    gaps = sorted(b - a for (a, _), (b, d) in zip(changes, changes[1:]) if d == 1)
    return dict(
        n=sum(delta for _, delta in changes),
        first_ms=ms(changes[0][0] - origin) if changes else None,
        p95_ms=ms(gaps[math.ceil(0.95 * len(gaps)) - 1]) if gaps else None,
        max_ms=ms(gaps[-1]) if gaps else None,
    )


def report(name, trace, lift, target):
    changes = [(b, n - m) for (a, m), (b, n) in zip(trace, trace[1:]) if n != m and b <= target]
    require(all(d > 0 for _, d in changes) and changes, "Missing frames or VO reset")
    before = [x for x in changes if x[0] < lift]
    after = [x for x in changes if x[0] >= lift]
    result = dict(
        path=name,
        first_ms=ms(changes[0][0]),
        lift_ms=ms(lift),
        state_after_lift_ms=ms(target - lift),
        state_ms=ms(target),
        missed=sum(d - 1 for _, d in changes),
        max_poll_ms=ms(max(b - a for (a, _), (b, _) in zip(trace, trace[1:]))),
    )
    if name in ("go", "menu"):
        # Press highlight may be followed by an intentional hold. The loading
        # indicator also idles by design. Report that wait separately from the
        # actual launch animation (native timeline is 142 ms).
        result["hold_n"] = sum(d for _, d in before)
        start = after[0][0] if after else lift
        result["tail"] = section([x for x in after if x[0] <= start + 0.15], lift)
        result["late_n"] = sum(d for t, d in after if t > start + 0.15)
    else:
        result["drag"] = section(before, 0)
        result["tail"] = section(after, lift)
    return result


def exercise(shades=False):
    require(sys.platform == "linux" and os.getuid() == 0 and APP.is_dir(), "Paired board only")
    sys.path[:0] = [str(ROOT / "tools")]
    from verify_buddy import maintenance
    from activate import idle
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call
    from gestures import DEVICE, verify, pressed, frame, CONTACT, coordinate
    from registry import list_apps
    from session import verified
    from desktop_ui import Desktop
    from pacing import refresh_rate
    from idle_display import counters

    with maintenance():
        token = idle()
        prefix = f"{token[0]} "
        require(
            "pineadesk.service" in Path("/proc", str(token[0]), "cgroup").read_text(), "Wrong owner"
        )

        def at(label):
            return state() == prefix + label and not BUSY.exists() and not PENDING.exists()

        def check(label):
            require(at(label) and only("pinea_desk") == token, "Foreground changed")
            require(lamp() > 0 and counts() > 0, "Display interrupted")
            require(
                not remaining()
                and not any(j["state"] == "running" for j in call("background")["jobs"]),
                "Other activity",
            )

        def verify_menu():
            apps = list_apps()
            require(
                [r["id"] for r in apps[:3]] == ["minicpm_go", "benchmark", "settings"],
                "Home changed",
            )
            ui = Desktop()
            for i, item in enumerate(apps[:8]):
                ui._tile(None, item, i)
            for _, _, target, path in PATHS:
                if len(path) != 2:
                    continue
                name = target.split()[1]
                require(ui.tap(*path) == name and verified(name), "Unverified target")

        def move(fd, name, src, dst, path):
            xy = points(path)
            hold = 0.12 if len(xy) == 1 else STEP * len(xy)
            require(at(src) and not pressed(fd), "Not idle")
            initial = counts()
            require(initial > 0, "VO unavailable")
            start_plane = counters(token[0])
            trace = [(0.0, initial + start_plane[2])]
            primary = initial
            step = 0
            down = False
            lift = None
            begin = due = clock()
            allowed = {prefix + src, prefix + dst, prefix + "returning"}
            if dst in (GO, MENU):
                allowed.add(prefix + "loading " + dst.split()[1])
            try:
                while True:
                    now = clock()
                    age = now - begin
                    require(age < 7, "Timed out: " + name)
                    require(not BUSY.exists() and not PENDING.exists(), "Busy")
                    if lift is None:
                        require(at(src) and pressed(fd) == down, "Input interrupted")
                        if age >= hold:
                            require(step == len(xy), "Gesture scheduler overrun")
                            frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])
                            down = False
                            lift = clock() - begin
                        elif step < len(xy) and age >= step * STEP:
                            a, b = coordinate(*xy[step])
                            events = [(3, 47, 0)]
                            if not step:
                                events.extend(
                                    [
                                        (1, CONTACT, 1),
                                        (3, 57, 1),
                                        (3, 48, 7),
                                        (3, 58, 45),
                                        (3, 53, a + 1),
                                        (3, 54, b + 1),
                                    ]
                                )
                            down = True
                            frame(fd, [*events, (3, 53, a), (3, 54, b)])
                            step += 1
                    else:
                        require(not pressed(fd), "User active")
                    label = state()
                    require(label in allowed, "Unexpected transition during " + name)
                    n = counts()
                    plane = counters(token[0])
                    require(
                        n >= primary and plane[3] == start_plane[3],
                        "VO interrupted or plane rejected",
                    )
                    primary = n
                    n += plane[2]
                    require(n >= trace[-1][1], "Compositor counter reset")
                    age = clock() - begin
                    trace.append((age, n))
                    if lift is not None and label == prefix + dst:
                        if name == "reset":
                            return
                        result = report(name, trace, lift, age)
                        result.update(primary=primary - initial, overlay=plane[2] - start_plane[2])
                        return result
                    due += POLL
                    now = clock()
                    if due < now:
                        due = now
                    if due > now:
                        time.sleep(due - now)
            finally:
                if down:
                    frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])

        def issue(name, src, dst, path):
            check(src)
            if len(path) == 2:
                require(src == "home" and dst in (GO, MENU), "Unsupported tap")
                verify_menu()
            with open(DEVICE, "r+b", buffering=0) as dev:
                fd = dev.fileno()
                verify(fd)
                result = move(fd, name, src, dst, path)
                # Quiet stabilisation is deliberately outside the histogram.
                until = clock() + 0.40
                while clock() < until:
                    require(at(dst) and not pressed(fd), "Unexpected state or touch")
                    time.sleep(0.035)
            check(dst)
            return result

        verify_menu()
        print("renderer", token[0], "refresh_hz", refresh_rate(), flush=True)
        issue("reset", "home", "home", (322, 470, 321, 302))
        if shades:
            for name, active, icon in (("go", GO, (89, 188)), ("menu", MENU, (238, 172))):
                issue(name, "home", active, icon)
                # The neutral middle of the top rim is outside app actions.
                shade = "shade " + active.split()[1]
                for action in (
                    (name + "-cancel", active, active, (330, 9, 330, 48)),
                    (name + "-shade", active, shade, (330, 9, 330, 164)),
                    (name + "-resume", shade, active, HOME),
                    (name + "-home", active, "home", HOME),
                ):
                    row = issue(*action)
                    print(json.dumps(row, separators=(",", ":")), flush=True)
                    require(row["drag"]["n"] > 0, "Missing interactive feedback")
            require(idle() == token, "Desktop changed")
            print("PASS Go and benchmark menu cancel, open, resume, home", flush=True)
            return
        for repeat in (1, 2):
            for action in PATHS:
                row = issue(*action)
                print(repeat, json.dumps(row, separators=(",", ":")), flush=True)
        require(idle() == token, "Desktop changed")
        print("PASS 12 paths, same renderer, home", flush=True)


def self_test():
    trace = [(0, 1), (0.03, 2), (0.115, 2), (0.14, 3), (0.16, 4), (0.19, 5), (0.36, 6), (0.46, 7)]
    row = report("go", trace, 0.12, 0.46)
    assert row["state_after_lift_ms"] == 340 and row["tail"]["n"] == 3 and row["late_n"] == 2
    assert row["tail"]["first_ms"] == 20 and row["tail"]["max_ms"] == 30
    row = report("pull", [(0, 1), (0.08, 2), (0.10, 3), (0.135, 5), (0.15, 6)], 0.12, 0.15)
    assert row["drag"]["p95_ms"] == 20 and row["tail"]["p95_ms"] == 15 and row["missed"] == 1
    assert len(PATHS) == 6 and all(len(points(t)) in (1, N) for _, _, _, t in PATHS)
    assert [t for _, _, _, t in PATHS if len(t) == 2] == [(89, 188), (238, 172)]
    print("PASS fixed targets, drag/release phases, hold and wait exclusion")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif __debug__ and sys.argv[1:] == ["--idle-paths"]:
        exercise()
    elif __debug__ and sys.argv[1:] == ["--idle-shades"]:
        exercise(True)
    else:
        raise SystemExit("Use --self-test, --idle-shades or --idle-paths")
