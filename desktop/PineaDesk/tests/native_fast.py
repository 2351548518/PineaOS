"""Explicit Settings lifecycle probe on the paired board. No clicks or screen capture."""

import os
from pathlib import Path
import signal
import sys
import time

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "tests")]
from native_live import WRAPPER
from install import APP, BACKUP, STATE, STOCK, digest, install
from native_cycle import target, timed
from activate import idle, wait_home
from device import only, check, counts, lamp, state, DEVICE_OPEN, pressed, BUSY, PENDING

# Install a one-use test harness only until home is ready. Neither the official
# Settings binary nor user settings are touched. The test has no autostart file.
TEST = b"""
    import native_return as adapter
    def emit(label):
        with (STATE/"native-timing").open("a") as f:
            print(round(time.monotonic()*1000),label,file=f)
    if not adapter.eligible():
        emit("ineligible")
        h.home()
        return
    def report(label):
        from shell_under_test import update_status
        update_status(label)
        emit(label)
    original=adapter.free
    observed=set()
    def free():
        ok=original()
        if ok not in observed:
            observed.add(ok)
            emit("available="+str(ok))
            if not ok:
                for line in adapter.VO.read_text().splitlines()[:12]:
                    emit(line[:164])
        return ok
    adapter.free=free
    passed=adapter.visit(h,report)
    emit("restored="+str(passed))
"""


def exercise():
    assert os.getuid() == 0
    assert digest(target) == "4bae71d87725e526a012115f49057b928436033c582d9d4d7da02ef5d8005161"
    assert digest(STOCK) == digest(BACKUP / "front.sh")
    assert not (STATE / "stock").exists() and (STATE / "inflight").exists()
    main = APP / "main.py"
    copy = APP / "shell_under_test.py"
    data = main.read_bytes()
    assert not copy.exists()
    marker = b"    host=Host(screen,touch,app,image)\n"
    assert data.count(marker) == 1
    seed = (
        data.replace(marker, marker + b"    del screen,touch\n")
        if b"    del screen,touch\n" not in data
        else data
    )
    go = STATE / "confirm-test"
    tick = STATE / "confirmed-time"
    record = STATE / "native-timing"
    assert not go.exists()
    tick.unlink(missing_ok=True)
    record.unlink(missing_ok=True)
    code = WRAPPER.replace(
        b"    h.released(470,414,0,0,.10)",
        b"    sys.path.insert(0," + repr(str(BASE / "app")).encode() + b")\n" + TEST,
    )
    assert b"adapter.visit" in code and b"h.released(" not in code
    compile(code, "trial", "exec")
    compile(seed, "host", "exec")
    token = idle()
    install(copy, seed)
    try:
        install(main, code)
        assert token == idle()
        (STATE / "inflight").unlink()
        os.kill(token[0], signal.SIGINT)
        active = wait_home(token)
    finally:
        if main.read_bytes() == code:
            install(main, data)
        copy.unlink(missing_ok=True)
    assert active == idle() and main.read_bytes() == data
    events = {}
    prev = counts()
    started = 0
    assert prev > 0 and lamp() > 0
    finish = time.monotonic() + 12
    dest = None
    try:
        with DEVICE_OPEN() as fd:
            if pressed(fd.fileno()):
                raise RuntimeError("Manual takeover")
            go.write_text(str(active[0]))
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
                    if "gap" in events and frame > 0 and light > 0:
                        events.setdefault("frame", now)
                        dest = only("settings")
                        if dest:
                            events["gap_ms"] = events["frame"] - events["gap"]
                            print("fast entry", events, flush=True)
                            break
                    if record.exists() and (
                        "restored=False" in record.read_text() or "ineligible" in record.read_text()
                    ):
                        break
                prev = frame
                time.sleep(0.012)
        if dest:
            assert dest == check("settings")
            assert os.path.samefile(Path("/proc", str(dest[0]), "exe"), target)
            timed(dest, "pinea_desk", "settings")
        time.sleep(0.5)
    finally:
        go.unlink(missing_ok=True)
        tick.unlink(missing_ok=True)
        if record.exists():
            print(record.read_text(), flush=True)
    assert dest and "restored=True" in record.read_text()
    assert active == idle() and (STATE / "inflight").exists() and not (STATE / "stock").exists()
    print("PASS same desktop and official settings", active[0])


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--settings"]:
        raise SystemExit("Explicit operation required")
    exercise()
