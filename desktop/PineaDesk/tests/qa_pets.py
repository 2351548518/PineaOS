"""Real desktop smoke test for the two new companions. Offline, idle home only."""

import hashlib
import json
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

    mode = UI / "buddy.json"
    pref = UI / "pet-skin.json"
    original = read(pref)["skin"]
    assert type(original) is int and 0 <= original < 6
    files = [UI / name for name in ("buddy-usage.json", "pet.json", "buddy-points.json")]
    before = [read(p) for p in files]
    checks = 0
    with maintenance(), open(DEVICE, "r+b", buffering=0) as touch:
        fd = touch.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        pins = json.loads((ROOT / "tools" / "pins_pets.json").read_bytes())
        assert (
            hashlib.sha256(Path(f"/proc/{pid}/exe").read_bytes()).hexdigest()
            == pins["new"]["frontend21"]
        )

        def safe():
            nonlocal checks
            checks += 1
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

        def act(label, x, y, duration=0.14, animated=False):
            assert only("pinea_desk") == token and not remaining() and safe()
            assert not any(j["state"] == "running" for j in call("background")["jobs"])
            c = counts()
            dispatch(fd, path_for((x, y)), duration, safe)
            settle(1.25 if animated else 0.6)
            delta = counts() - c
            print(label, "VO frames", delta, flush=True)
            assert delta >= (4 if animated else 1)

        def switch(i):
            act("open", 419, 65)
            act("select-" + str(i), 194 + 59 * i, 45)
            assert read(pref) == {"skin": i}
            act("close", 572, 45)

        settle(0.85)
        for i in (4, 5):
            if read(pref) != {"skin": i}:
                switch(i)
            for j in range(3):
                act("tap-%s-%s" % (i, j + 1), 285, 65, animated=True)
            act("hug-" + str(i), 285, 65, 0.96, True)
            assert read(pref) == {"skin": i}
        if read(pref) != {"skin": original}:
            switch(original)
        assert idle() == token
    time.sleep(3)
    assert (
        state() == f"{pid} home" and "[ITP]" not in Path("/proc/ax_proc/vin/statistics").read_text()
    )
    assert not BUSY.exists() and read(mode) == {"mode": "off"}
    assert read(pref) == {"skin": original} and [read(p) for p in files] == before
    print(
        "PASS",
        checks,
        "checks, original selection restored, progress, offline and cloud budget unchanged, VIN inactive",
    )


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle"]:
        raise SystemExit("Use --idle with offline mode enabled")
    run()
