"""Explicit, reversible timing of the installed Settings frontend. No UI input."""

from pathlib import Path
import sys, time, os, signal, subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from activate import idle
from install import STATE, STOCK, BACKUP, digest
from device import only, check, counts, lamp, state, DEVICE_OPEN, pressed, BUSY, PENDING, remaining

target = Path("/maixapp/apps/settings/settings")
clock = time.monotonic


def timed(tok, name, source):
    old = counts()
    assert old > 0 and lamp() > 0
    with DEVICE_OPEN() as fd:
        if pressed(fd.fileno()) or only(source) != tok or BUSY.exists() or remaining():
            raise RuntimeError("Foreground changed")
        if source == "pinea_desk":
            assert state() == str(tok[0]) + " home"
            assert b"/maixapp/apps/settings/" in PENDING.read_bytes()
            (STATE / "inflight").unlink()
        else:
            assert not PENDING.exists()
        t = clock()
        os.kill(tok[0], signal.SIGINT)
        events = {}
        received = False
        while clock() - t < 13:
            now = round((clock() - t) * 1000)
            if pressed(fd.fileno()):
                raise RuntimeError("Manual takeover")
            frame = counts()
            light = lamp()
            if frame < old:
                events.setdefault("layer_gap", now)
            if light <= 0:
                events.setdefault("dark", now)
            if light > 0 and "dark" in events:
                events.setdefault("lit", now)
            if "layer_gap" in events and frame > 0 and light > 0:
                events.setdefault("frame", now)
                received = True
            if not Path("/proc", str(tok[0])).exists():
                events.setdefault("exited", now)
            if received and (name != "pinea_desk" or state().endswith(" home")):
                if only(name):
                    events["owner_ready"] = now
                    if "layer_gap" in events:
                        events["gap_ms"] = events["frame"] - events["layer_gap"]
                    print(name, events, flush=True)
                    return only(name)
            time.sleep(0.012)
        raise RuntimeError("Timed out " + str(events))


def cycle(preload, probe=False):
    assert os.getuid() == 0 and digest(STOCK) == digest(BACKUP / "front.sh")
    assert digest(target) == "4bae71d87725e526a012115f49057b928436033c582d9d4d7da02ef5d8005161"
    who = idle()
    if preload:
        sys.path.insert(0, "/maixapp/apps/pinea_desk")
        from main import read_ahead

        print("prefetch bytes", read_ahead("settings"), flush=True)
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "from maix import app;app.switch_app('settings')"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    ticket = PENDING.read_bytes()
    assert len(ticket) <= 256 and b"/maixapp/apps/settings/" in ticket
    try:
        dest = timed(who, "settings", "pinea_desk")
    finally:
        if only("pinea_desk") == who and PENDING.is_file() and PENDING.read_bytes() == ticket:
            PENDING.unlink()
    assert dest == check("settings")
    assert os.path.samefile(Path("/proc", str(dest[0]), "exe"), target)
    if probe:
        try:
            path = Path(__file__).resolve().parents[1] / "app" / "exclusive_pet.py"
            subprocess.run(
                [sys.executable, "-I", "-B", str(path), "--probe", "settings", "--seconds", "2"],
                timeout=9,
                check=True,
            )
        finally:
            assert dest == check("settings")
            timed(dest, "pinea_desk", "settings")
    else:
        timed(dest, "pinea_desk", "settings")
    assert (STATE / "inflight").exists() and not (STATE / "stock").exists()


if __name__ == "__main__":
    if sys.argv[1:] not in (["--baseline"], ["--prefetch"], ["--overlay"]):
        raise SystemExit("Explicit mode required")
    cycle(sys.argv[1] == "--prefetch", sys.argv[1] == "--overlay")
