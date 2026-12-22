"""Exercise self-recovery and a genuine application handoff with an unmodified menu only."""

import os, subprocess, time, signal, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from migrate_session import verify, MANAGER, ctl
from verify_buddy import maintenance
from activate import idle, wait_home, STATE, require
from device import only, pressed, DEVICE_OPEN, PENDING, lamp, counts


def check():
    with maintenance():
        owner = int(ctl("show", "pineadesk", "-p", "MainPID", "--value"))

        def child(pid):
            pp = Path("/proc", str(pid), "stat").read_text().rsplit(") ", 1)[1].split()[1]
            require(int(pp) == owner, "Changed system session")

        initial = idle()
        verify(initial)
        child(initial[0])
        # The service stays up. Terminate only the idle frontend, never an active client.
        before = time.monotonic()
        os.kill(initial[0], signal.SIGTERM)
        again = wait_home(initial)
        verify(again)
        print(
            "Recovered desktop within %.2fs (includes 450ms stability check)"
            % (time.monotonic() - before),
            flush=True,
        )
        child(again[0])
        require(idle() == again, "Desktop busy")
        subprocess.run(
            [sys.executable, "-B", "-I", "-c", "from maix import app; app.switch_app('benchmark')"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=8,
        )
        ticket = PENDING.read_bytes()
        try:
            require(
                ticket == b"/maixapp/apps/benchmark/main.py\nbenchmark\n\n", "Unexpected ticket"
            )
            with DEVICE_OPEN() as f:
                require(not pressed(f.fileno()) and only("pinea_desk") == again, "Manual input")
                os.kill(again[0], signal.SIGINT)
        except BaseException:
            if PENDING.exists() and PENDING.read_bytes() == ticket:
                PENDING.unlink()
            raise
        end = time.monotonic() + 12
        while time.monotonic() < end:
            app = only("benchmark")
            if app:
                break
            time.sleep(0.12)
        require(app, "Independent application did not start")
        child(app[0])
        print("Independent menu started", app[0], flush=True)
        time.sleep(1.35)
        with DEVICE_OPEN() as f:
            require(
                only("benchmark") == app
                and not pressed(f.fileno())
                and counts() > 0
                and lamp() > 0,
                "Busy or no frame",
            )
            os.kill(app[0], signal.SIGINT)
        last = wait_home(again)
        child(last[0])
        verify(last)
        print("Returned to the same session", owner, "no benchmark case run", flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--idle-recovery"]:
    check()
