"""Explicit idle-only Rust camera edge transitions. No captures or in-app taps."""

import sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rust_navigation import (
    maintenance,
    idle,
    STATE,
    require,
    only,
    state,
    lamp,
    counts,
    BUSY,
    PENDING,
    remaining,
    DEVICE,
    path_for,
    dispatch,
    verify,
    pressed,
    verified,
    list_apps,
)
from session import SDK_ROOT, sdk_ready


def camera_child(pid):
    target = str((SDK_ROOT / "camera/libapp.so").resolve())
    for maps in Path("/proc").glob("[0-9]*/maps"):
        try:
            parent = maps.with_name("stat").read_text().rsplit(")", 1)[1].split()[1]
            if parent == str(pid) and target in maps.read_text():
                return True
        except (OSError, UnicodeError):
            continue
    return False


def exercise():
    with maintenance():
        token = idle()
        pid = token[0]
        prefix = f"{pid} "
        require(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(),
            "Unmanaged session",
        )
        require(sdk_ready("camera") and verified("camera"), "Unverified Rust camera")
        visible = 0

        def check():
            nonlocal visible
            require(not BUSY.exists() and not PENDING.exists() and not remaining(), "Activity")
            require(
                only("pinea_desk") == token and state().startswith(prefix), "Foreground changed"
            )
            require(lamp() > 0 and counts() > 0, "Display interrupted")
            visible += 1

        def issue(source, row, destination):
            check()
            require(state() == prefix + source, "Unexpected source")
            if source == "home" and len(row) == 2:
                require((STATE / "qa-page").read_text("ascii").strip() == f"{pid} 0", "Wrong page")
                require(
                    [a["id"] for a in list_apps()[:4]]
                    == ["minicpm_go", "benchmark", "settings", "camera"],
                    "Registry changed",
                )
            if source in ("active camera", "shade camera"):
                require(camera_child(pid), "Camera unavailable")
            with open(DEVICE, "r+b", buffering=0) as f:
                fd = f.fileno()
                verify(fd)
                require(not pressed(fd), "User active")
                dispatch(
                    fd,
                    path_for(row),
                    0.16 if len(row) == 2 else 0.38,
                    lambda: state() == prefix + source
                    and not PENDING.exists()
                    and not BUSY.exists(),
                )
            released = time.monotonic()
            while time.monotonic() - released < 6:
                check()
                if state() == prefix + destination:
                    delay = round((time.monotonic() - released) * 1000)
                    time.sleep(2.2 if destination == "active camera" else 0.42)
                    check()
                    require(state() == prefix + destination, "Unexpected change")
                    print(source, "->", destination, "release_to_state_ms", delay, flush=True)
                    return
                time.sleep(0.04)
            raise RuntimeError("Expected " + destination + ", saw " + state())

        # Page reset also updates the gated page report after pet suspension.
        time.sleep(1.4)
        issue("home", [322, 470, 321, 302], "home")
        issue("home", [552, 170], "active camera")
        issue("active camera", [312, 6, 314, 181], "shade camera")
        issue("shade camera", [306, 469, 306, 298], "active camera")
        issue("active camera", [306, 469, 306, 298], "home")
        issue("home", [552, 170], "active camera")
        issue("active camera", [306, 469, 306, 298], "home")
        print("PASS Rust camera shade/home", visible, "display checks", flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle-camera"]:
        raise SystemExit("use --idle-camera")
    exercise()
