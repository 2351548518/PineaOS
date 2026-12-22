"""USB device validation after explicit user approval. No physical input or media generation."""

import os
import time
import sys
from pathlib import Path
import subprocess
import signal

sys.path.insert(0, "/maixapp/apps/minicpm_go")
from gesture_runner import only
from gestures import DEVICE, pressed
from harness import call
from background import remaining
from live import BUSY

ROOT = Path("/run/pineadesk")
PENDING = Path("/tmp/run_app.txt")
VO = Path("/proc/ax_proc/vo/layer_status")
PWM = Path("/sys/class/pwm/pwmchip0/pwm3")


def counts():
    try:
        state = VO.read_text().split(" layer0 info ", 1)[1].split(" layer30 info ", 1)[0]
        row = state.split("ADJ-CNT", 1)[1].strip().splitlines()[0].split()
        return int(row[6])
    except (OSError, ValueError, IndexError):
        return -1


def lamp():
    try:
        return int((PWM / "enable").read_text()) * int((PWM / "duty_cycle").read_text())
    except (ValueError, OSError):
        return -1


def check(name):
    token = only(name)
    if not token or remaining() or BUSY.exists() or PENDING.exists():
        raise RuntimeError("Foreground not idle")
    if any(j["state"] == "running" for j in call("background")["jobs"]):
        raise RuntimeError("Running tasks")
    with DEVICE_OPEN() as fd:
        for _ in range(13):
            if pressed(fd.fileno()):
                raise RuntimeError("Physical contact")
            time.sleep(0.07)
    if only(name) != token:
        raise RuntimeError("Owner changed")
    return token


def DEVICE_OPEN():
    return open(DEVICE, "rb", buffering=0)


def enter(source):
    token = check(source)
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "from maix import app;app.switch_app('pinea_desk')"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    ticket = PENDING.read_bytes()
    if b"/maixapp/apps/pinea_desk/" not in ticket or len(ticket) > 256:
        raise RuntimeError("Unexpected request")
    with DEVICE_OPEN() as fd:
        if pressed(fd.fileno()) or BUSY.exists() or only(source) != token or remaining():
            if PENDING.exists() and PENDING.read_bytes() == ticket:
                PENDING.unlink()
            raise RuntimeError("Manual takeover")
    os.kill(token[0], signal.SIGINT)


def state():
    try:
        return (ROOT / "state").read_text().strip()
    except OSError:
        return ""


def monitor(previous=0):
    end = time.monotonic() + 70
    seen = 0
    start = 0
    prev = ""
    last = 0
    samples = 0
    low = 9999999
    high = 0
    until = 0
    gap = False
    while time.monotonic() < end:
        current = state()
        if not seen and current.endswith(" home") and current != str(previous) + " home":
            seen = int(current.split()[0])
            start = time.monotonic()
        if seen:
            if current != prev:
                print("state", round((time.monotonic() - start) * 1000), current, flush=True)
            n = counts()
            light = lamp()
            low = min(low, light)
            high = max(high, light)
            if n < last or light <= 0 or not current.startswith(str(seen) + " "):
                gap = True
            last = n
            samples += 1
        prev = current
        report = ROOT / "trial.log"
        if report.exists():
            msg = report.read_text()
            if "FAIL" in msg:
                print(msg)
                raise RuntimeError("Trial failed")
            if "PASS" in msg:
                print(msg)
                print(
                    "VO samples",
                    samples,
                    "final received",
                    last,
                    "PWM range",
                    low,
                    high,
                    "gap",
                    gap,
                )
                if gap or samples < 50 or not only("pinea_desk") or not current.endswith(" home"):
                    raise RuntimeError("Display interrupted")
                return
        time.sleep(0.015)
    raise TimeoutError("Desktop not ready")


if __name__ == "__main__":
    if sys.argv[1:] == ["--trial"]:
        old = only("pinea_desk")
        source = "pinea_desk" if old else ("minicpm_go" if only("minicpm_go") else "launcher")
        if old and state() != str(old[0]) + " home":
            raise SystemExit("Not at home")
        enter(source)
        monitor(old[0] if old else 0)
    else:
        print("owner", only("pinea_desk"), "state", state(), "PWM", lamp(), "frames", counts())
