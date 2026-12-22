"""Paired desktop, companion enabled. Two live camera handoffs. No captures.

VO changes measure submissions to the display layer, not optical scanout.
Only the first home page camera tile and the bottom gesture lane are touched.
"""

import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
APP = Path("/maixapp/apps/pinea_desk")
clock = time.monotonic
ACTIVE = "active camera"
HOME = "home"
ICON = (552, 170)
SWIPE = (306, 469, 306, 298)


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def exercise():
    require(
        sys.platform == "linux" and os.getuid() == 0 and APP.is_dir(), "Use paired board as root"
    )
    sys.path[:0] = [str(APP), str(ROOT / "tests")]
    from qa_paths import points, ms, section, POLL, STEP
    from device import only, state, lamp, counts, PENDING, remaining, call
    from gestures import DEVICE, verify, pressed, frame, coordinate, CONTACT
    from buddy_io import UI, BUSY, STATE, read, MediaLease
    from buddy_ui import hit
    from registry import list_apps
    from session import SDK_ROOT, sdk_ready, verified
    from desktop_ui import Desktop
    from pacing import refresh_rate
    from navigation import edge

    who = only("pinea_desk")
    require(
        who and "pineadesk.service" in Path("/proc", str(who[0]), "cgroup").read_text(),
        "Wrong owner",
    )
    pid = who[0]
    prefix = f"{pid} "
    pref = read(UI / "buddy.json")
    require(pref in ({"mode": "cloud"}, {"mode": "local"}), "Companion disabled")
    require(edge(SWIPE[0], SWIPE[1], 0, SWIPE[3] - SWIPE[1]) == "home", "Changed gesture")
    lease = MediaLease()

    def camera_child():
        target = str((SDK_ROOT / "camera/libapp.so").resolve())
        for maps in Path("/proc").glob("[0-9]*/maps"):
            try:
                if maps.with_name("stat").read_text().rsplit(")", 1)[1].split()[1] == str(pid):
                    if target in maps.read_text():
                        return True
            except (OSError, UnicodeError):
                continue
        return False

    def menu():
        apps = list_apps()
        require(
            [a["id"] for a in apps[:4]] == ["minicpm_go", "benchmark", "settings", "camera"],
            "Registry changed",
        )
        ui = Desktop()
        for i, item in enumerate(apps[:8]):
            ui._tile(None, item, i)
        require(
            ui.tap(*ICON) == "camera" and not hit(*ICON, False) and not hit(*ICON, True),
            "Camera tile moved",
        )
        require(sdk_ready("camera") and verified("camera"), "Unverified Rust camera")

    def owner():
        try:
            token = lease.token_at_path()
        except FileNotFoundError:
            return False
        require(token and token[2] == str(pid), "Foreign media owner")
        return read(UI / ".buddy-media") == token

    def guard(label):
        require(state() == prefix + label and only("pinea_desk") == who, "Foreground changed")
        require(
            not PENDING.exists() and not remaining() and not (STATE / "buddy-pause").exists(),
            "Activity",
        )
        require(
            read(UI / "buddy.json") == pref
            and not any(j["state"] == "running" for j in call("background")["jobs"]),
            "Mode or task changed",
        )
        require(lamp() > 0 and counts() > 0 and not pressed(fd), "Display or input interrupted")
        if label == HOME:
            require(owner(), "Companion does not own camera")
        else:
            require(not BUSY.exists() and camera_child(), "Camera not ready")

    def quiet(label, seconds):
        # The desktop re-acquires its media lease asynchronously after an app.
        limit = clock() + 10
        since = None
        while clock() < limit:
            require(
                not pressed(fd) and not PENDING.exists() and state() == prefix + label,
                "User active",
            )
            require(not (STATE / "buddy-pause").exists() and lamp() > 0, "Desktop changed")
            ready = owner()
            if ready if label == HOME else not BUSY.exists():
                if since is None:
                    since = clock()
                if clock() - since >= seconds:
                    guard(label)
                    return
            else:
                since = None
            time.sleep(0.03)
        raise RuntimeError("Media handoff not settled")

    def stamp():
        st = (STATE / "state").stat()
        return st.st_ino, st.st_mtime_ns

    def move(kind):
        require(kind in ("reset", "open", "back"), "Unexpected action")
        source = ACTIVE if kind == "back" else HOME
        target = ACTIVE if kind == "open" else HOME
        if source == HOME:
            menu()
        guard(source)
        xy = points(ICON if kind == "open" else SWIPE)
        hold = 0.135 if kind == "open" else STEP * len(xy)
        allowed = {prefix + source, prefix + target}
        if kind == "open":
            allowed.add(prefix + "loading camera")
        if kind == "back":
            allowed.add(prefix + "returning")
        down = False
        step = 0
        lift = None
        changes = []
        max_poll = 0.0
        last = counts()
        require(last > 0, "VO unavailable")
        begin = due = previous = clock()
        try:
            while True:
                now = clock()
                require(
                    now - begin < 8
                    and not PENDING.exists()
                    and not (STATE / "buddy-pause").exists(),
                    "Timed out or busy",
                )
                require(pressed(fd) == down, "Input interrupted")
                label = state()
                require(label in allowed, "Unexpected transition")
                if lift is None:
                    require(label == prefix + source, "Changed before lift")
                    if source == HOME:
                        require(owner(), "Desktop lease changed")
                    else:
                        require(not BUSY.exists(), "Media busy")
                    if now - begin >= hold:
                        require(step == len(xy), "Gesture overrun")
                        # Exclude press highlights and the last drag submission.
                        baseline = stamp()
                        last = counts()
                        require(last > 0, "VO unavailable")
                        frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])
                        down = False
                        lift = clock()
                    elif step < len(xy) and now - begin >= step * STEP:
                        a, b = coordinate(*xy[step])
                        ev = [(3, 47, 0)]
                        if not step:
                            ev.extend(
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
                        frame(fd, [*ev, (3, 53, a), (3, 54, b)])
                        step += 1
                elif BUSY.exists():
                    owner()
                n = counts()
                require(n >= last and lamp() > 0, "Display interrupted")
                now = clock()
                max_poll = max(max_poll, now - previous)
                previous = now
                if lift is not None and n > last:
                    changes.append((now - lift, n - last))
                last = n
                if lift is not None and label == prefix + target and stamp() != baseline:
                    # qa-page is only written under maintenance. The home gesture
                    # instead has to produce a new, atomic home status after lift.
                    if kind == "reset":
                        return stamp()
                    require(changes, "No post-lift VO submissions")
                    return dict(
                        path=kind,
                        first_vo_ms=ms(changes[0][0]),
                        state=target,
                        release_to_state_ms=ms(now - lift),
                        max_poll_ms=ms(max_poll),
                        first_150ms=section(
                            [v for v in changes if v[0] <= changes[0][0] + 0.15], 0
                        ),
                        missed=sum(d - 1 for _, d in changes),
                    )
                due = max(clock(), due + POLL)
                if due > clock():
                    time.sleep(max(0, due - clock()))
        finally:
            if down:
                frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])

    with open(DEVICE, "r+b", buffering=0) as dev:
        fd = dev.fileno()
        verify(fd)
        quiet(HOME, 2.1)
        print("renderer", pid, "refresh_hz", refresh_rate(), "pet", pref["mode"], flush=True)
        for cycle in (1, 2):
            home = move("reset")
            quiet(HOME, 0.42)
            require(stamp() == home, "Home changed after reset")
            print(cycle, json.dumps(move("open")), flush=True)
            quiet(ACTIVE, 1.9)
            print(cycle, json.dumps(move("back")), flush=True)
            quiet(HOME, 2.1)
        print("PASS camera handoff twice, desktop media lease restored", flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle-camera"]:
        raise SystemExit("use --idle-camera")
    exercise()
