"""Activate at the next normal launcher dispatch, rolling back if home fails to appear."""

import os
from pathlib import Path
import signal
import sys
import time
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from install import STATE, place, require, digest, STOCK, ORIGINAL, BACKUP
from launcher import change
from device import only, state, check, counts, lamp, enter, BUSY, PENDING

ROOT = Path(__file__).resolve().parents[1]


def wait_home(previous):
    end = time.monotonic() + 13
    while time.monotonic() < end:
        token = only("pinea_desk")
        if (
            token
            and token != previous
            and state() == str(token[0]) + " home"
            and counts() > 0
            and lamp() > 0
        ):
            time.sleep(0.45)
            if only("pinea_desk") == token:
                print(
                    "Resident home active", token[0], "frames", counts(), "PWM", lamp(), flush=True
                )
                return token
        time.sleep(0.21)
    raise RuntimeError("New desktop not ready")


def idle():
    token = check("pinea_desk")
    require(state() == str(token[0]) + " home", "Desktop in use")
    return token


def enable():
    prev = idle()
    require(digest(STOCK) == ORIGINAL, "Not starting from the stock launcher")
    place(False)
    subprocess.run(["/bin/sh", "-n", str(ROOT / "tools" / "front.sh")], check=True)
    require(idle() == prev, "Owner changed")
    try:
        change("enable")
        require(
            only("pinea_desk") == prev and not BUSY.exists() and not PENDING.exists(),
            "Check foreground",
        )
        os.kill(prev[0], signal.SIGINT)
        wait_home(prev)
        require((STATE / "inflight").exists(), "Not using the default wrapper")
        print("Startup handoff verified", flush=True)
    except BaseException:
        if digest(STOCK) != ORIGINAL:
            change("restore")
        raise


def fallback_test():
    token = idle()
    require(
        (STATE / "inflight").exists() and digest(STOCK) == digest(BACKUP / "front.sh"),
        "Not at default home",
    )
    # Exercise recovery after an unclean desktop exit. Only the verified PineaDesk
    # frontend receives SIGINT, never the daemon. Re-enter through stock dispatch.
    os.kill(token[0], signal.SIGINT)
    end = time.monotonic() + 9
    while time.monotonic() < end:
        found = only("launcher")
        if found and counts() > 0 and lamp() > 0:
            print("Stock fallback active", found[0], flush=True)
            break
        time.sleep(0.17)
    else:
        change("restore")
        raise RuntimeError("Did not see stock frontend")
    enter("launcher")
    wait_home(token)


if __name__ == "__main__":
    if sys.argv[1:] == ["--enable"]:
        enable()
    elif sys.argv[1:] == ["--check-fallback"]:
        fallback_test()
    else:
        raise SystemExit("--enable or --check-fallback")
