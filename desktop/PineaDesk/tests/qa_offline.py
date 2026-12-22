"""Exercise the deployed desktop's pet. Never opt in to a sensor or an API."""

import hashlib
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def run():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
    from activate import idle
    from device import state, only, counts, lamp, remaining, PENDING, call
    from gestures import DEVICE, dispatch, verify, pressed, path_for
    from verify_buddy import maintenance
    from buddy_io import BUSY, UI, STATE, read
    from publish_offline_pet import ELF

    mode = UI / "buddy.json"
    before = read(UI / "buddy-usage.json")
    frame_checks = 0
    with maintenance(), open(DEVICE, "r+b", buffering=0) as touch:
        fd = touch.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        assert hashlib.sha256(Path(f"/proc/{pid}/exe").read_bytes()).hexdigest() == ELF

        def safe():
            nonlocal frame_checks
            frame_checks += 1
            return (
                state() == f"{pid} home"
                and not PENDING.exists()
                and not BUSY.exists()
                and read(mode) == {"mode": "off"}
                and lamp() > 0
                and (STATE / "buddy-pause").exists()
                and "[ITP]" not in Path("/proc/ax_proc/vin/statistics").read_text()
            )

        def settle(duration):
            until = time.monotonic() + duration
            while time.monotonic() < until:
                assert not pressed(fd) and safe()
                time.sleep(0.055)

        def act(label, x, y, duration, animated=True):
            assert only("pinea_desk") == token and not remaining() and safe()
            assert not any(j["state"] == "running" for j in call("background")["jobs"])
            c = counts()
            dispatch(fd, path_for((x, y)), duration, safe)
            settle(1.28 if animated else 0.62)
            delta = counts() - c
            print(label, "VO frames", delta, flush=True)
            assert delta >= (4 if animated else 1)

        settle(0.75)
        for i in range(3):
            act("tap-" + str(i + 1), 285, 65, 0.14)
        act("hold-hug", 285, 65, 1.0)
        act("open-choices", 419, 65, 0.15, False)
        stamp = mode.stat().st_mtime_ns
        act("select-offline", 520, 409, 0.15)
        assert mode.stat().st_mtime_ns != stamp
        act("tap-after-mode-save", 285, 65, 0.15)
        assert idle() == token
    time.sleep(3)
    assert not BUSY.exists() and read(mode) == {"mode": "off"}
    assert read(UI / "buddy-usage.json") == before
    assert (
        state() == f"{pid} home" and "[ITP]" not in Path("/proc/ax_proc/vin/statistics").read_text()
    )
    print(
        "PASS",
        frame_checks,
        "checks, offline after guard removed, VIN inactive, cloud budget unchanged",
    )


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle"]:
        raise SystemExit("Use --idle with offline mode enabled")
    run()
