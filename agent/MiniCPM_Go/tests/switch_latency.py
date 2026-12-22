"""Opt-in timing on the paired board. No pixels, keystrokes, mic or conversation text are read.
Only moves between the idle Desktop and MiniCPM Go or Benchmark. Save drafts first.
"""

import os, sys, time, signal, subprocess
from pathlib import Path

APP = Path("/maixapp/apps/minicpm_go")
sys.path.insert(0, str(APP))
from gesture_runner import only
from gestures import DEVICE, pressed
from harness import call
from background import remaining

PENDING = Path("/tmp/run_app.txt")
PWM = Path("/sys/class/pwm/pwmchip0/pwm3")
LAYER = Path("/proc/ax_proc/vo/layer_status")
MONO = time.monotonic


def counters():
    try:
        state = LAYER.read_text()
        block = state.split(" layer0 info ", 1)[1].split(" layer30 info ", 1)[0]
        row = block.split("ADJ-CNT", 1)[1].strip().splitlines()[0].split()
        return int(row[6])
    except (OSError, ValueError, IndexError):
        return -1


def backlight():
    try:
        return int((PWM / "enable").read_text()) * int((PWM / "duty_cycle").read_text())
    except (ValueError, OSError):
        return -1


def idle(target):
    who = only(target)
    if not who or PENDING.exists():
        raise RuntimeError("Not on an idle " + target)
    if any(j["state"] == "running" for j in call("background")["jobs"]):
        raise RuntimeError("Task running")
    with open(DEVICE, "rb", buffering=0) as fd:
        for _ in range(12):
            if pressed(fd.fileno()):
                raise RuntimeError("Manual touch")
            time.sleep(0.065)
    if not valid(target, who):
        raise RuntimeError("Application or media in use")
    return who


def valid(target, who):
    return (
        only(target) == who and not remaining() and not Path("/maixapp/modelbest/run/busy").exists()
    )


def switch(source, destination="minicpm_go"):
    if source not in ("launcher", "benchmark", "minicpm_go") or destination not in (
        "benchmark",
        "minicpm_go",
    ):
        raise ValueError("Unexpected timing target")
    target = destination if source == "launcher" else "launcher"
    who = idle(source)
    ticket = None
    if source == "launcher":
        # Stock switch request prepared off the timed path. No desktop icons are tapped.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "from maix import app;app.switch_app(" + repr(target) + ")",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
        )
        ticket = PENDING.read_bytes()
        if ("/maixapp/apps/" + target + "/").encode() not in ticket or len(ticket) > 256:
            raise RuntimeError("Unexpected switch request")
    try:
        with open(DEVICE, "rb", buffering=0) as fd:
            if pressed(fd.fileno()) or not valid(source, who):
                raise RuntimeError("No longer idle")
        if (PENDING.read_bytes() if PENDING.exists() else None) != ticket:
            raise RuntimeError("Switch changed")
        results = []
        now = MONO()

        def event(k, v):
            results.append((round((MONO() - now) * 1000), k, v))

        prev, n = counters(), backlight()
        event("initial frames", prev)
        event("pwm", n)
        os.kill(who[0], signal.SIGINT)
        pid = 0
        unseen = True
        first = None
        gone = False
        while MONO() - now < 10:
            if not gone and not os.path.isdir("/proc/" + str(who[0])):
                gone = True
                event("old process gone", 1)
            if not pid and gone:
                # The launcher daemon is the parent, never signal any new process.
                for name in os.listdir("/proc"):
                    if name.isdigit():
                        try:
                            if os.readlink(
                                "/proc/" + name + "/cwd"
                            ) == "/maixapp/apps/" + target or (
                                target == "launcher"
                                and os.readlink("/proc/" + name + "/exe")
                                == "/maixapp/apps/launcher/launcher"
                            ):
                                pid = int(name)
                                if pid != os.getpid():
                                    event("new process", pid)
                                    break
                                pid = 0
                        except OSError:
                            pass
            if pid and unseen:
                try:
                    d = "/proc/%d/fd/" % pid
                    if any(os.readlink(d + f) == DEVICE for f in os.listdir(d)):
                        event("touch", 1)
                        unseen = False
                except OSError:
                    pass
            cur, pwm = counters(), backlight()
            if pwm != n:
                event("pwm", pwm)
            if cur != prev:
                if cur < prev or prev < 0 or (gone and cur < 6):
                    event("received", cur)
                if cur > 0 and gone and not first:
                    first = MONO()
            prev, n = cur, pwm
            if first and not unseen and MONO() - first > 1.55:
                break
            time.sleep(0.012)
        print(source, "->", target, "ms", results, flush=True)
        if not only(target):
            raise RuntimeError("Target not ready")
    finally:
        if (
            ticket
            and only("launcher") == who
            and PENDING.exists()
            and PENDING.read_bytes() == ticket
        ):
            PENDING.unlink()


if __name__ == "__main__":
    if sys.argv[1:] in (["--cycle"], ["--benchmark-cycle"]):
        if only("minicpm_go"):
            switch("minicpm_go")
        if "--benchmark-cycle" in sys.argv:
            switch("launcher", "benchmark")
            switch("benchmark")
        switch("launcher")
    else:
        print("Passive only. Video frames", counters(), "PWM", backlight())
