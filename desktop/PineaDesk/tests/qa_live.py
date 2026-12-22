"""Idle-only board test. --cat explicitly selects the new appearance, leaving other settings alone."""

import os, sys, time, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_buddy import maintenance
from activate import idle, STATE, require
from device import only, state, lamp, counts, BUSY, PENDING, remaining
from gestures import DEVICE, path_for, dispatch, verify, pressed
from session import verified
from registry import list_apps


def exercise(cat):
    with maintenance():
        token = idle()
        pid = token[0]
        prefix = f"{pid} "
        require(verified("minicpm_go") and verified("benchmark"), "Application changed")
        require(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(),
            "Unmanaged session",
        )
        visible = 0

        def check():
            nonlocal visible
            require(not BUSY.exists() and not PENDING.exists() and not remaining(), "Activity")
            require(
                only("pinea_desk") == token and state().startswith(prefix), "Foreground changed"
            )
            require(lamp() > 0 and counts() > 0, "Display interrupted")
            visible += 1
            return True

        def wait(label):
            until = time.monotonic() + 6
            while time.monotonic() < until:
                check()
                if state() == prefix + label:
                    time.sleep(0.38)
                    check()
                    require(state() == prefix + label, "Unexpected change")
                    print(label, flush=True)
                    return
                time.sleep(0.06)
            raise RuntimeError("Expected " + label + ", saw " + state())

        def issue(source, row, hold=0.38):
            check()
            require(state() == prefix + source, "Unexpected state")
            with open(DEVICE, "r+b", buffering=0) as f:
                fd = f.fileno()
                verify(fd)
                require(not pressed(fd), "User active")
                dispatch(
                    fd,
                    path_for(row),
                    0.16 if len(row) == 2 else hold,
                    lambda: state() == prefix + source
                    and not PENDING.exists()
                    and not BUSY.exists(),
                )
            time.sleep(0.26)

        go = "active minicpm_go"
        wait("home")
        # Start on page one even when the previous program was on another page.
        issue("home", [322, 470, 321, 302])
        wait("home")
        require(
            [a["id"] for a in list_apps()[:3]] == ["minicpm_go", "benchmark", "settings"],
            "Home changed",
        )
        import overview
        from buddy_io import UI
        from buddy_cat import get_skin
        from install import APP, SRC, digest

        for file in (
            "overview.py",
            "main.py",
            "buddy.py",
            "buddy_ui.py",
            "buddy_cat.py",
            "buddy_cat.rgbz",
        ):
            require(digest(APP / file) == digest(SRC / "app" / file), "Renderer sources changed")
        if cat:
            selection = UI / "pet-skin.json"
            require(not selection.exists() or get_skin(selection, -1) == 3, "Preference changed")
            issue("home", [408, 60])
            wait("home")
            from buddy_ui import _PICKER

            (left, top, right, bottom), key = _PICKER[3]
            require(key == "skin3", "Unexpected picker ordering")
            issue("home", [(left + right) // 2, (top + bottom) // 2])
            wait("home")
            require(get_skin(selection, -1) == 3, "Cat not selected")
            issue("home", [574, 50])
            wait("home")
            print("Companion switch OK", flush=True)
        issue("home", [89, 188])
        wait(go)
        issue(go, [311, 469, 311, 319], 0.78)
        wait("overview")
        require(overview.read(STATE)[:1] == ["minicpm_go"], "Recent order")
        issue("overview", [111, 213])
        wait(go)
        issue(go, [311, 469, 311, 319])
        wait("home")
        issue("home", [239, 178])
        wait("active benchmark")
        issue("active benchmark", [306, 469, 306, 298])
        wait("home")
        issue("home", [319, 423])
        wait("overview")
        require(overview.read(STATE)[:2] == ["benchmark", "minicpm_go"], "Recent order")
        issue("overview", [321, 233])
        wait(go)
        issue(go, [314, 469, 314, 329])
        wait("home")
        issue("home", [328, 7, 328, 168])
        wait("settings")
        issue("settings", [242, 428])  # 最近使用
        wait("overview")
        issue("overview", [9, 202, 130, 201])
        wait("home")
        issue("home", [328, 469, 328, 288], 0.76)
        wait("overview")
        issue("overview", [325, 467, 326, 288])
        wait("home")
        print("PASS recent launcher and held swipe", visible, "display samples", flush=True)


if __name__ == "__main__" and sys.argv[1:] in (["--idle"], ["--idle", "--cat"]):
    exercise("--cat" in sys.argv)
