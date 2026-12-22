"""Explicit idle-only upgrade and real camera test. Respect the user's saved mode."""

from pathlib import Path
import sys, os, subprocess, time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app"), str(ROOT / "tests")]
from activate import idle, STATE, require
from device import only, state, BUSY, DEVICE_OPEN, pressed, PENDING
from buddy_io import UI, read, MediaLease


@contextmanager
def maintenance():
    flag = STATE / "buddy-pause"
    require(os.getuid() == 0 and not flag.exists() and not flag.is_symlink(), "Busy")
    token = only("pinea_desk")
    pref = read(UI / "buddy.json")
    require(pref in ({}, {"mode": "off"}, {"mode": "cloud"}, {"mode": "local"}), "Unexpected mode")

    def available():
        require(
            only("pinea_desk") == token
            and state() == str(token[0]) + " home"
            and not PENDING.exists()
            and read(UI / "buddy.json") == pref,
            "User active",
        )
        if BUSY.exists():
            owner = read(UI / ".buddy-media")
            require(
                owner and owner == MediaLease().token_at_path() and owner[2] == str(token[0]),
                "Device busy",
            )

    require(token, "No desktop")
    with DEVICE_OPEN() as fp:
        for _ in range(45):
            require(not pressed(fp.fileno()), "Physical input")
            time.sleep(0.07)
        available()
    with flag.open("x") as f:
        f.write("buddy-live")
    try:
        until = time.monotonic() + 10
        while BUSY.exists() and time.monotonic() < until:
            time.sleep(0.12)
        require(idle() == token and read(UI / "buddy.json") == pref, "User active")
        yield pref
    finally:
        if flag.is_file() and flag.read_text() == "buddy-live":
            flag.unlink()


def run(folder):
    with maintenance() as pref:
        subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools/update_pair.py"), "--from-go", str(folder)],
            check=True,
        )
        require(read(UI / "buddy.json") == pref, "Mode changed")
        subprocess.run(
            [sys.executable, "-B", str(ROOT / "tests/buddy_live.py"), "--idle-camera"], check=True
        )
        require(read(UI / "buddy.json") == pref, "Mode changed")
        print("Saved preference preserved", flush=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3 or sys.argv[1] != "--idle-camera-from-go":
        raise SystemExit("use --idle-camera-from-go <verified staged project>")
    run(Path(sys.argv[2]).resolve(strict=True))
