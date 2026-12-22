"""Authorised idle-only panel check. Never presses the start control."""

import hashlib, json, os, sys, time, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]


def run():
    from activate import idle
    from device import state, only, counts, lamp, remaining, PENDING, call
    from gestures import DEVICE, dispatch, verify, pressed, path_for
    from verify_buddy import maintenance
    from buddy_io import BUSY, STATE, UI, read, MediaLease

    mode = UI / "buddy.json"
    skin = read(UI / "pet-skin.json")
    expected = json.loads((ROOT / "tools" / "pins_live_audio.json").read_bytes())["new"][
        "frontend21"
    ]
    with open(DEVICE, "r+b", buffering=0) as touch:
        fd = touch.fileno()
        verify(fd)
        with maintenance():
            token = idle()
            pid = token[0]
            assert hashlib.sha256(Path(f"/proc/{pid}/exe").read_bytes()).hexdigest() == expected

            def safe():
                return (
                    state() == f"{pid} home"
                    and not PENDING.exists()
                    and lamp() > 0
                    and read(UI / "pet-skin.json") == skin
                )

            def wait(t):
                end = time.monotonic() + t
                while time.monotonic() < end:
                    assert safe() and not pressed(fd)
                    time.sleep(0.05)

            def tap(key, secs=0.65, min_frames=1):
                assert only("pinea_desk") == token and safe() and not remaining()
                assert not any(j["state"] == "running" for j in call("background")["jobs"])
                point = {
                    "panel": (419, 65),
                    "cloud": (317, 372),
                    "talk": (540, 325),
                    "cancel": (107, 415),
                    "close": (572, 45),
                }[key]
                baseline = counts()
                dispatch(fd, path_for(point), 0.15, safe)
                wait(secs)
                diff = counts() - baseline
                print(key, "frames", diff)
                assert diff >= min_frames

            pref = read(mode)
            assert pref in ({"mode": "off"}, {"mode": "cloud"})
            if pref["mode"] == "off":
                tap("panel")
                tap("cloud")
            assert read(mode) == {"mode": "cloud"}
        for _ in range(60):
            wait(0.22)
            if BUSY.exists() and "[ITP]" in Path("/proc/ax_proc/vin/statistics").read_text():
                break

        def camera():
            owner = read(UI / ".buddy-media")
            assert owner and owner == MediaLease().token_at_path() and owner[2] == str(pid)
            assert read(mode) == {"mode": "cloud"}
            assert "[ITP]" in Path("/proc/ax_proc/vin/statistics").read_text()
            assert not (STATE / "buddy-pause").exists()

        camera()
        wait(2.5)
        tap("panel", 1.3, 3)
        quota = read(UI / "buddy-usage.json")
        tap("talk", 1.2, 3)
        camera()
        for child in subprocess.check_output(
            ["ps", "--ppid", str(pid), "-o", "pid="], text=True
        ).split():
            try:
                assert b"ambient_voice.py" not in Path(f"/proc/{child}/cmdline").read_bytes()
            except FileNotFoundError:
                pass
        tap("cancel", 0.95, 2)
        assert read(UI / "buddy-usage.json") == quota
        tap("close")
        camera()
        assert read(UI / "pet-skin.json") == skin
        print("PASS unchanged companion, cloud on, live preview refreshed, no approval or call")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle-enable-cloud"]:
        raise SystemExit(2)
    run()
