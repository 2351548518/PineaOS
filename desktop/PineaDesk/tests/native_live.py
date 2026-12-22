"""One-shot test of the real Host confirmation path on this paired, idle unit."""

from pathlib import Path
import os, sys, signal, time

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "tools"))
sys.path.insert(0, str(BASE / "tests"))
from install import APP, BACKUP, STATE, STOCK, digest, install
from native_cycle import target, timed
from activate import idle, wait_home
from device import only, check, counts, lamp, state, DEVICE_OPEN, pressed, BUSY, PENDING

# The controller restores the ordinary entry point before the test can start.
WRAPPER = b"""from pathlib import Path
import os,sys,time
home=Path(__file__).resolve().parent
sys.path.insert(0,str(home))
from shell_under_test import run,STATE
def exercise(h):
    ticket=STATE/"confirm-test"
    until=time.monotonic()+10
    while not ticket.exists() and time.monotonic()<until:
        if h.touch.read()[2]:return
        time.sleep(.024)
    if not ticket.is_file() or ticket.read_text()!=str(os.getpid()):return
    ticket.unlink()
    if h.ui.tap(393,188)!="settings" or h.touch.read()[2]:return
    if hasattr(h.ui,"target_at"):return  # pre-0.13 two-tap protocol only
    h.choose("settings")
    if not h.confirm or h.confirm['id']!="settings":return
    until=time.monotonic()+.65
    while time.monotonic()<until:
        if h.touch.read()[2]:
            h.home()
            return
        time.sleep(.015)
    flag=STATE/"confirmed-time"
    flag.write_text(str(time.monotonic_ns()))
    h.released(470,414,0,0,.10)
run(exercise)
"""


def measure():
    assert digest(target) == "4bae71d87725e526a012115f49057b928436033c582d9d4d7da02ef5d8005161"
    assert digest(STOCK) == digest(BACKUP / "front.sh")
    main = APP / "main.py"
    copy = APP / "shell_under_test.py"
    data = (BASE / "app/main.py").read_bytes()
    assert not copy.exists() and main.read_bytes() == data
    go = STATE / "confirm-test"
    tick = STATE / "confirmed-time"
    assert not go.exists()
    tick.unlink(missing_ok=True)
    token = idle()
    install(copy, data)
    try:
        install(main, WRAPPER)
        assert token == idle()
        (STATE / "inflight").unlink()
        os.kill(token[0], signal.SIGINT)
        active = wait_home(token)
    finally:
        if main.read_bytes() == WRAPPER:
            install(main, data)
        copy.unlink(missing_ok=True)
    assert active == idle() and main.read_bytes() == data
    events = {}
    old = counts()
    prev = old
    started = 0
    assert old > 0 and lamp() > 0
    finish = time.monotonic() + 12
    with DEVICE_OPEN() as fd:
        if pressed(fd.fileno()):
            raise RuntimeError("Manual takeover")
        go.write_text(str(active[0]))
        try:
            while time.monotonic() < finish:
                if pressed(fd.fileno()):
                    raise RuntimeError("Manual takeover")
                if not started and tick.exists():
                    try:
                        started = int(tick.read_text())
                    except ValueError:
                        pass
                frame = counts()
                light = lamp()
                if started:
                    now = round((time.monotonic_ns() - started) / 1e6)
                    if frame < prev:
                        events.setdefault("gap", now)
                    if light <= 0:
                        events.setdefault("dark", now)
                    if "dark" in events and light > 0:
                        events.setdefault("lit", now)
                    if not Path("/proc", str(active[0])).exists():
                        events.setdefault("exit", now)
                    if "gap" in events and frame > 0 and light > 0:
                        events.setdefault("frame", now)
                        if only("settings"):
                            events["gap_ms"] = events["frame"] - events["gap"]
                            print("real confirmation -> settings", events, flush=True)
                            break
                prev = frame
                time.sleep(0.012)
            else:
                raise TimeoutError(str(events))
        finally:
            go.unlink(missing_ok=True)
            tick.unlink(missing_ok=True)
    dest = check("settings")
    assert os.path.samefile(Path("/proc", str(dest[0]), "exe"), target)
    timed(dest, "pinea_desk", "settings")
    assert (STATE / "inflight").exists() and not (STATE / "stock").exists()


if __name__ == "__main__":
    if sys.argv[1:] != ["--settings"]:
        raise SystemExit("--settings required")
    measure()
