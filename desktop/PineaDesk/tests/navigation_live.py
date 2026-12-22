"""One-shot edge integration test on an idle, known PineaDesk renderer. No captures or model calls."""

import os, sys, time, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_buddy import maintenance
from activate import idle, STATE, require
from device import only, state, lamp, counts, BUSY, PENDING, remaining
from gestures import DEVICE, path_for, dispatch, verify, pressed
from session import verified
from registry import list_apps


def exercise():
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

        def issue(source, row):
            check()
            require(state() == prefix + source, "Unexpected state")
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
        # Pull a little, let go. Do not turn a cancelled drag into a tap.
        issue("home", [162, 9, 162, 58])
        wait("home")
        issue("home", [330, 9, 332, 143])
        wait("settings")
        issue("settings", [627, 219, 494, 220])
        wait("home")
        issue("home", [397, 174])
        wait("system settings")
        issue("system settings", [8, 198, 170, 192])
        wait("home")
        issue("home", [397, 174])
        wait("system settings")
        issue("system settings", [235, 6, 238, 143])
        wait("shade settings")
        issue("shade settings", [330, 469, 328, 322])
        wait("system settings")
        issue("system settings", [330, 469, 328, 322])
        wait("home")
        issue("home", [179, 432])
        wait(go)
        # A side swipe from AI should pop exactly one page before leaving Go.
        issue(go, [8, 205, 164, 210])
        wait(go)
        issue(go, [631, 175, 502, 173])
        wait("home")
        issue("home", [464, 431])
        wait(go)
        issue(go, [310, 469, 310, 355])
        wait("home")
        issue("home", [89, 188])
        wait(go)
        issue(go, [222, 10, 222, 145])
        wait("shade minicpm_go")
        issue("shade minicpm_go", [326, 469, 328, 325])
        wait(go)
        issue(go, [326, 469, 328, 325])
        wait("home")
        issue("home", [238, 172])
        wait("active benchmark")
        issue("active benchmark", [277, 468, 276, 330])
        wait("home")
        print("PASS", visible, "display samples, renderer", pid, flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--idle-navigation"]:
    exercise()
