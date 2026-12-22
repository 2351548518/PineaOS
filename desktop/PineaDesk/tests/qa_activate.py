"""One-time, explicitly authorised switch to cloud mode on the idle desktop."""

from pathlib import Path
import hashlib, json, os, sys, time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]


def main():
    from activate import idle
    from device import state, only, counts, lamp, remaining, PENDING, call
    from gestures import DEVICE, dispatch, verify, pressed, path_for
    from verify_buddy import maintenance
    from buddy_io import BUSY, UI, STATE, read

    mode = UI / "buddy.json"
    assert read(mode) == {"mode": "off"} and read(UI / "buddy-sharing.json") in (
        {},
        {"summary": False},
    )
    with maintenance(), open(DEVICE, "r+b", buffering=0) as touch:
        fd = touch.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        pins = json.loads((ROOT / "tools" / "pins_companion.json").read_bytes())
        assert (
            hashlib.sha256(Path(f"/proc/{pid}/exe").read_bytes()).hexdigest()
            == pins["new"]["frontend21"]
        )

        def safe():
            return (
                state() == f"{pid} home"
                and not PENDING.exists()
                and not BUSY.exists()
                and lamp() > 0
                and (STATE / "buddy-pause").exists()
            )

        def tap(label, x, y):
            assert safe() and only("pinea_desk") == token and not remaining() and not pressed(fd)
            assert read(mode) == {"mode": "off"}
            assert not any(j["state"] == "running" for j in call("background")["jobs"])
            before = counts()
            dispatch(fd, path_for((x, y)), 0.16, safe)
            for _ in range(10):
                time.sleep(0.055)
                assert safe() and not pressed(fd)
            delta = counts() - before
            print(label, "VO frames", delta)
            assert delta > 0

        tap("panel", 419, 65)
        tap("memory", 91, 325)
        tap("back", 108, 411)
        tap("cloud", 320, 410)
        assert read(mode) == {"mode": "cloud"}
    for _ in range(45):
        if state() != f"{pid} home":
            break
        if BUSY.exists() and "[ITP]" in Path("/proc/ax_proc/vin/statistics").read_text():
            print("Desktop identified, cloud mode saved, camera streaming")
            return
        time.sleep(0.3)
    print("Cloud mode saved. Camera not confirmed.")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--enable-cloud-120"]:
        raise SystemExit(2)
    main()
