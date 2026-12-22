"""Paired-board back navigation. No screen readback, model calls, or saved media.

--idle covers Go quick tools, Settings device information and the benchmark
root only. --idle-all adds the camera's settings sheet. No benchmark controls,
history, shutter, microphone, settings choices or file actions are touched.
"""

import os
import sys
from pathlib import Path
from hashlib import sha256
from time import monotonic as clock, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from qa_resume import owner, check, vin_rate, HOME, UP, ICONS

# At y=375 the preview ends above the gesture and the camera tabs start
# below it. Neither direction crosses the shutter or the capture toolbar.
LEFT = (6, 375, 178, 375)
RIGHT = (633, 375, 461, 375)
OPEN = {"minicpm_go": (449, 42), "settings": (95, 122), "camera": (550, 420)}
TITLES = {"minicpm_go": "quick tools", "settings": "device info", "camera": "camera settings"}
LIBRARIES = {
    "camera": "bab39a1174cdb090d38f48fcf78dfbac46b3b606a2af7998c7153c65c405e425",
    "settings": "08e18c0b7e760143b67888b13fdc7c8e2625ea43a98610b395c57bb0ba53f845",
    "benchmark": "8a4681c14d60f6cb6e8940a14e2260fa7a02d256a2b58f7d95d129c282334990",
}
GO = {
    "main.py": "552e5269332b6ec19624754cf3cb1f77eee28a0f7b90212d8caefd71b64eb140",
    "chat_ui.py": "f57ef2dbaff3f7ef564b25501397f46d96d0be25c966b2201214d054e5b074a2",
    "panel.py": "d9a9a9062853306b4826919413ba77ed8a1872ff3d15bf92204a40e8ac2bd7cb",
}


def select(args):
    default = ("minicpm_go", "settings", "benchmark")
    if args == ["--idle"]:
        return default
    if args == ["--idle-all"]:
        return (*default, "camera")
    if args == ["--idle-camera"]:
        return ("camera",)
    if len(args) == 2 and args[0] == "--idle" and args[1] in default:
        return (args[1],)
    raise SystemExit("use --idle [minicpm_go|settings|benchmark], --idle-camera or --idle-all")


def pinned(path, digest):
    check(path.resolve(strict=True) == path and path.is_file(), "Invalid reviewed file")
    st = path.stat()
    check(
        st.st_uid == 0 and not st.st_mode & 0o022 and st.st_size < 8 * 1024 * 1024, "Untrusted file"
    )
    check(sha256(path.read_bytes()).hexdigest() == digest, "Changed version " + path.name)


def exercise(cases):
    check(__debug__ and sys.platform == "linux" and os.getuid() == 0, "Use the paired device")
    sys.path.insert(0, str(ROOT / "tools"))
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, BUSY, PENDING, remaining, call
    from gestures import DEVICE, path_for, dispatch, verify, pressed
    from session import SDK_ROOT, APPS, verified, verified_port, sdk_ready
    from registry import list_apps
    from desktop_ui import Desktop

    def library(name):
        if name == "minicpm_go":
            check(verified(name), "Go changed")
            for file, digest in GO.items():
                pinned(APPS / name / file, digest)
            return None
        check(verified_port(name) if name == "settings" else verified(name), "Entry changed")
        check(sdk_ready(name), "No Rust page")
        root = SDK_ROOT.resolve(strict=True)
        check(root.parent == SDK_ROOT.parent and root.name.startswith("rust-"), "Changed release")
        lib = root / name / "libapp.so"
        pinned(lib, LIBRARIES[name])
        return str(lib)

    libs = {n: library(n) for n in cases}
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
        current = HOME
        last = checks = 0
        identity = None

        def sample():
            nonlocal last, checks
            check(
                not BUSY.exists() and not PENDING.exists() and (STATE / "buddy-pause").exists(),
                "New activity",
            )
            value = counts()
            check(value >= last and value > 0 and lamp() > 0, "Display interrupted")
            last = value
            checks += 1
            text = state()
            check(text.startswith(prefix), "Renderer changed")
            return text[len(prefix) :]

        def stable(seconds):
            start = last
            end = clock() + seconds
            while True:
                check(not pressed(fd) and sample() == current, "Unexpected input or foreground")
                if clock() >= end:
                    return last - start
                sleep(0.032)

        def same():
            check(only("pinea_desk") == token and not remaining(), "Owner or task changed")
            if current != HOME:
                check(
                    library(name) == libs[name] and owner(pid, name, libs[name]) == identity,
                    "Foreground process or mapping changed",
                )

        def issue(row, dst, why, loading=None):
            nonlocal current
            same()
            if current == HOME:
                check(
                    row == UP or (loading in cases and row == ICONS[loading]),
                    "Unexpected desktop input",
                )
            else:
                check(row in (LEFT, RIGHT) or row == OPEN.get(name), "Unexpected application input")
            check(
                not any(j["state"] == "running" for j in call("background")["jobs"]),
                "Background job",
            )
            check(not pressed(fd) and sample() == current, "Not idle")
            before = last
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
            while True:
                check(not pressed(fd), "Physical input")
                label = sample()
                check(label in allowed, "Unexpected transition " + current + " -> " + label)
                if label == dst and last > before:
                    break
                check(clock() - released < 7, "No visible response for " + why)
                sleep(0.024)
            current = dst
            stable(0.75 if loading else 0.48)
            print(why, "->", dst, "VO submissions", last - before, flush=True)

        def preview(cold=False):
            limit = clock() + 7
            while cold and vin_rate() <= 0 and clock() < limit:
                stable(0.15)
            rate = vin_rate()
            count = stable(0.65)
            check(rate > 0 and count >= 5, "No live preview")
            print("preview VIN Hz", rate, "VO in 650 ms", count, flush=True)

        print("renderer", pid, "tests", *cases, flush=True)
        stable(0.65)
        old = pg.stat().st_mtime_ns if pg.exists() else None
        issue(UP, HOME, "reset page")
        check(pg.stat().st_mtime_ns != old, "Stale desktop page record")
        for name in cases:
            check(current == HOME and pg.read_text().strip() == f"{pid} 0", "Wrong desktop page")
            apps = list_apps()
            check([a["id"] for a in apps[:4]] == list(ICONS), "Registry changed")
            ui = Desktop()
            for i, item in enumerate(apps[:8]):
                ui._tile(None, item, i)
            check(
                ui.target_at(*ICONS[name]) == name and library(name) == libs[name],
                "Unverified target",
            )
            active = "system settings" if name == "settings" else "active " + name
            issue(ICONS[name], active, "launch " + name, loading=name)
            identity = owner(pid, name, libs[name])
            if name == "camera":
                preview(True)
            if name in OPEN:
                issue(OPEN[name], active, "open " + TITLES[name])
                same()
                if name == "camera":
                    # The Rust settings page ignores incoming preview frames
                    # until Back returns to Preview. VIN must stay live.
                    quiet = stable(0.65)
                    check(vin_rate() > 0 and quiet < 5, "Camera settings not confirmed")
                    print("settings VO in 650 ms", quiet, flush=True)
                side = LEFT if name == "settings" else RIGHT
                issue(side, active, "pop " + TITLES[name] + (" left" if side == LEFT else " right"))
                same()
                if name == "camera":
                    preview()
                print("preserved", name, "pid", identity[0], "birth", identity[1], flush=True)
            # Requiring Home on the next gesture detects a swallowed pop.
            side = LEFT if name in ("minicpm_go", "camera") else RIGHT
            issue(side, HOME, "exit " + name + (" left" if side == LEFT else " right"))
            check(idle() == token, "Changed renderer")
        print("PASS", len(cases), "apps", checks, "display checks, home", flush=True)


if __name__ == "__main__":
    exercise(select(sys.argv[1:]))
