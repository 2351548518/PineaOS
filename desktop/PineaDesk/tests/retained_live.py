"""Compare two independent benchmark MENU launches. No benchmark case or capture."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_buddy import maintenance
from activate import idle, STATE, require
from device import only, check, state, lamp, counts, BUSY, PENDING, remaining, DEVICE_OPEN
from gestures import DEVICE, path_for, dispatch, verify, pressed
from session import verified
from registry import list_apps

FLAG = STATE / "disable-retained"


def parent(pid):
    return int(Path("/proc", str(pid), "stat").read_text().rsplit(") ", 1)[1].split()[1])


def settle(predicate, timeout=5):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = predicate()
        if result:
            return result
        time.sleep(0.06)
    raise RuntimeError("Unexpected state: " + state())


def issue(token, row, duration, observe=lambda: None):
    def ready():
        return (
            state() == f"{token[0]} home"
            and not BUSY.exists()
            and not PENDING.exists()
            and not remaining()
        )

    require(ready() and only("pinea_desk") == token, "Desktop no longer idle")
    with open(DEVICE, "r+b", buffering=0) as f:
        fd = f.fileno()
        verify(fd)
        require(not pressed(fd), "User active")
        dispatch(fd, path_for(row), duration, ready, observe)


def measure(action):
    """Use the absent layer and disabled PWM samples as separate proxies."""
    start = None

    def arm():
        nonlocal start
        # Called immediately before the synthetic lift or verified SIGINT.
        require(start is None and counts() > 0 and lamp() > 0, "No stable display")
        start = time.monotonic()

    gap = dark = lit = None
    with DEVICE_OPEN() as f:
        require(not pressed(f.fileno()) and counts() > 0 and lamp() > 0, "Not ready")
        action(arm)
        require(start is not None, "Missing timing marker")
        while time.monotonic() - start < 12:
            require(not pressed(f.fileno()), "User active")
            frames = counts()
            light = lamp()
            ms = round(1000 * (time.monotonic() - start))
            if frames <= 0 and gap is None:
                gap = ms
            if light <= 0 and dark is None:
                dark = ms
            if dark is not None and light > 0 and lit is None:
                lit = ms
            if gap is not None and frames > 0 and light > 0:
                return dict(
                    first_ms=ms, vo_gap_ms=ms - gap, pwm_off_ms=None if dark is None else lit - dark
                )
            time.sleep(0.012)
    return None


def exercise(retain, owner):
    token = idle()
    prefix = f"{token[0]} "
    require(parent(token[0]) == owner and FLAG.exists() != retain, "Wrong session or route")
    issue(token, [324, 469, 328, 320], 0.35)
    time.sleep(0.5)
    apps = list_apps()
    require(
        len(apps) > 1 and apps[1]["id"] == "benchmark" and verified("benchmark"), "Menu changed"
    )
    # The long-press release itself launches the menu. No further taps.
    into = measure(lambda arm: issue(token, [240, 172], 1.08, arm))
    child = settle(lambda: only("benchmark"))
    require(parent(child[0]) in (owner, token[0]), "Unrelated menu")
    held = parent(child[0]) == token[0]
    if held:
        require(state() == prefix + "exclusive benchmark", "Unexpected shell state")
    require(check("benchmark") == child and verified("benchmark"), "Menu no longer idle")

    def leave(arm):
        with DEVICE_OPEN() as f:
            require(
                only("benchmark") == child
                and not pressed(f.fileno())
                and not BUSY.exists()
                and not PENDING.exists()
                and not remaining()
                and parent(child[0]) == (token[0] if held else owner),
                "Activity",
            )
            arm()
            os.kill(child[0], signal.SIGINT)

    back = measure(leave)
    last = settle(lambda: (v if (v := only("pinea_desk")) and state() == f"{v[0]} home" else None))
    require(parent(last[0]) == owner and idle() == last, "Changed system session")
    print(
        "expected",
        "retained" if retain else "cold",
        "held",
        held,
        "renderer",
        token[0],
        last[0],
        "enter",
        into,
        "return",
        back,
        flush=True,
    )
    require(
        into and back and held == retain and (last == token) == retain,
        "Route or measurement changed",
    )


def compare():
    with maintenance():
        owner = int(
            subprocess.check_output(["systemctl", "show", "pineadesk", "-p", "MainPID", "--value"])
        )
        require(owner > 1 and not FLAG.is_symlink(), "Missing system manager or unsafe flag")
        tag = f"timing-{os.getpid()}"
        with FLAG.open("x") as fp:
            fp.write(tag)
        try:
            exercise(False, owner)
        finally:
            if FLAG.is_file() and not FLAG.is_symlink() and FLAG.read_text() == tag:
                FLAG.unlink()
        exercise(True, owner)


if __name__ == "__main__" and sys.argv[1:] == ["--idle-benchmark"]:
    compare()
