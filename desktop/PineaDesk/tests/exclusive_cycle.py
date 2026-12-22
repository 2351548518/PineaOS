"""Explicit hardware test of the audited benchmark menu and one authorized gesture."""

from pathlib import Path
import os, signal, sys, subprocess, time

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1] / "tools"),
    str(Path(__file__).resolve().parent),
]
from activate import idle, wait_home
from device import check, state, only, PENDING, pressed, DEVICE_OPEN, BUSY, remaining
from install import STATE

sys.path.insert(0, "/maixapp/apps/pinea_desk")
from routine import trusted_benchmark
from exclusive_pet import _ticket
from gestures import PRESETS
from gesture_runner import run


def exercise():
    assert trusted_benchmark() and os.getuid() == 0
    who = idle()
    assert not PENDING.exists()
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "from maix import app;app.switch_app('benchmark')"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    ticket = PENDING.read_bytes()
    assert b"/maixapp/apps/benchmark/" in ticket and len(ticket) < 300
    try:
        with DEVICE_OPEN() as fd:
            assert (
                only("pinea_desk") == who
                and not pressed(fd.fileno())
                and not BUSY.exists()
                and not remaining()
            )
            assert state() == str(who[0]) + " home" and _ticket() == "benchmark", "handoff format"
            (STATE / "inflight").unlink()
            os.kill(who[0], signal.SIGINT)
    finally:
        if (
            (STATE / "inflight").exists()
            and only("pinea_desk") == who
            and PENDING.is_file()
            and PENDING.read_bytes() == ticket
        ):
            PENDING.unlink()
    _, target, actions = PRESETS["mode"]
    assert target == "benchmark" and actions == [[58, 448], [24, 24]]
    records = []

    def report(label, n):
        records.append((label, n))

    run(target, actions, report)
    print("verified switch, driver updates", records)
    assert records[-1] == ("已验证切换模式并回到桌面", 2)
    assert wait_home(who)
    print("PASS mode and back dispatched to the exclusive benchmark menu, desktop active")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--mode-and-back"]:
        raise SystemExit("Explicit operation required")
    exercise()
