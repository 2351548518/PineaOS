"""Real Go chat composer → PineaDesk → SDK. Explicit modes only. Does not read the gallery."""

import sys, time, os, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    "/maixapp/apps/minicpm_go",
    "/maixapp/apps/pinea_desk",
    str(ROOT / "tests"),
    str(ROOT / "tools"),
]
from panel import Panel
import harness
from sequence import parse_sequence
from run_receipt import STATUS, PENDING as INTENT, summary
from session import verified, verified_port, sdk_ready, SDK_ROOT
from registry import list_apps
from qa_resume import ICONS, UP, PULL, owner
from verify_buddy import maintenance
from activate import idle, STATE
from device import only, state, lamp, counts, remaining, call, BUSY, PENDING
from gestures import DEVICE, path_for, dispatch, verify, pressed

EXPECTED = [
    ["settings", "home"],
    ["settings", "brightness:70", "home", "pet"],
    ["camera", "home", "pet"],
    ["settings", "home", "pet", "camera", "home"],
    ["camera", "snap", "photos", "view"],
    ["settings", "read", "home"],
]


def compose(index):
    p = Panel(lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Unexpected request")))
    p.handle("compose")
    points = [(121, 142), (299, 194 + index * 43)]
    for pair in points:
        p.render()
        p.tap(*pair)
    assert parse_sequence(p.input_text) == EXPECTED[index]
    print("Verified composer", p.input_text)
    return points


def newshot():
    # No directory enumeration. Watch new link creation in today's folder.
    import ctypes as c
    import datetime as dt

    dest = Path("/maixapp/share/picture") / dt.datetime.now().strftime("%Y-%m-%d")
    if not dest.exists():
        return lambda: print("New daily folder; verified by SDK receipt only")
    assert dest.resolve() == dest
    lib = c.CDLL(None)
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0 and lib.inotify_add_watch(fd, os.fsencode(dest), 0x100 | 0x80) >= 0

    def report():
        import struct, re

        found = []
        try:
            raw = os.read(fd, 8192)
        except BlockingIOError:
            raw = b""
        finally:
            os.close(fd)
        while raw:
            wd, mask, cookie, n = struct.unpack("iIII", raw[:16])
            name = raw[16 : 16 + n].split(b"\0")[0]
            raw = raw[16 + n :]
            if re.fullmatch(rb"[0-9]{6}_[0-9]{6}\.jpg", name):
                found.append(name.decode())
        if found:
            print(
                "New JPEG links", len(found), str(dest / found[0]), (dest / found[0]).stat().st_size
            )
        assert len(found) <= 1

    return report


def run(index, *, cancel=False):
    points = compose(index)
    assert verified("minicpm_go") and all(
        sdk_ready(k) and verified_port(k) for k in ["camera", "settings", "photos"]
    )
    assert [a["id"] for a in list_apps()[:4]] == list(ICONS)
    assert harness.execution_mode(harness.call("timeline")["session"]["id"]) == "full"
    with maintenance(), open(DEVICE, "r+b", buffering=0) as screen:
        fd = screen.fileno()
        verify(fd)
        token = idle()
        pid = token[0]

        def label():
            actual = state()
            assert actual.startswith(f"{pid} ") and lamp() > 0 and counts() > 0
            return actual.split(" ", 1)[1]

        def tap(position, expected, delay=0.27):
            assert only("pinea_desk") == token and label() == expected and not pressed(fd)
            assert not (BUSY.exists() or PENDING.exists() or remaining())
            dispatch(
                fd,
                path_for(position),
                0.13 if len(position) == 2 else 0.34,
                lambda: label() == expected,
                lambda: None,
            )
            time.sleep(delay)
            assert not pressed(fd)

        def wait(dst, allowed, timeout=6):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                assert not pressed(fd)
                now = label()
                if now == dst:
                    return
                if now not in allowed:
                    raise AssertionError("Unexpected foreground " + now)
                time.sleep(0.025)
            raise AssertionError("Timed out before " + dst)

        original = lamp()
        assert original % 950 == 0
        print("initial", label(), pid, original // 950)
        assert not any(j["state"] == "running" for j in call("background")["jobs"])
        tap(UP, "home", 0.45)
        assert (STATE / "qa-page").read_text().strip() == f"{pid} 0"
        current = "active minicpm_go"
        tap(ICONS["minicpm_go"], "home")
        wait(current, {"home", "loading minicpm_go"})
        time.sleep(0.9)
        owner(pid, "minicpm_go", None)
        tap((582, 425), current, 0.45)
        for p in points:
            tap(p, current, 0.4)
        assert not INTENT.exists()
        start = time.monotonic()
        report = newshot() if index == 4 else None
        previous = ""
        hit = False
        marker = None
        try:
            tap((524, 425), current, 0.075)
            while time.monotonic() - start < 23:
                assert not pressed(fd)
                fg = label()
                if previous != fg:
                    print(round(time.monotonic() - start, 2), fg, lamp() // 950)
                    previous = fg
                if INTENT.exists() and not marker:
                    marker = json.loads(INTENT.read_bytes())
                    assert marker["steps"] == EXPECTED[index]
                if marker and STATUS.exists():
                    status = json.loads(STATUS.read_bytes())
                    if status["tag"] == marker["tag"]:
                        if status["status"] != "active":
                            break
                        if cancel and not hit and fg == "system settings" and status["done"]:
                            tap((252, 37), fg, 0.15)
                            hit = True
                time.sleep(0.024)
            else:
                raise RuntimeError("Expected handoff did not settle")
            print(status["status"], status["done"], summary(marker, status))
            if cancel:
                assert (
                    hit
                    and status["status"] == "stop:touch"
                    and len(status["done"]) == 1
                    and lamp() == original
                )
            else:
                assert (
                    status["status"] == "done" and [s[0] for s in status["done"]] == EXPECTED[index]
                )
                if index == 1:
                    assert lamp() == 66500
                if index == 5:
                    assert status["facts"] and "亮度" in status["facts"][0]
                if index == 4:
                    assert label() == "system photos"
                    time.sleep(1.45)
                    assert label() == "system photos"
                else:
                    assert label() == "home"
        finally:
            if report:
                report()
            if not pressed(fd) and label() == "error":
                time.sleep(0.82)
                if label() == "error":
                    tap(UP, "error", 0.48)
            if not pressed(fd) and label() in ("system photos", "system settings", "active camera"):
                tap(UP, label(), 0.2)
                wait("home", {"system photos", "system settings", "active camera", "returning"}, 8)
            if (
                index == 1
                and not cancel
                and label() == "home"
                and lamp() == 66500
                and lamp() != original
            ):
                time.sleep(0.7)
                tap(PULL, "home", 0.5)
                tap((169 + round((original // 950 - 10) * 335 / 90), 103), "settings", 0.44)
                tap(UP, "settings", 0.5)
                print("restored display", lamp() // 950)
        time.sleep(0.4)
        assert idle() == token and lamp() == original
        print("PASS", index, "cancel" if cancel else "verified", "stable home", pid)


if __name__ == "__main__":
    assert __debug__ and os.getuid() == 0
    args = sys.argv[1:]
    if args == ["--idle-once-keep-photo"]:
        with (ROOT / "qa46/capture-once").open("x") as f:
            f.write("one attempt")
        run(4)
    elif args == ["--idle-cancel"]:
        run(1, cancel=True)
    elif len(args) == 2 and args[0] == "--idle" and args[1] in ("0", "1", "2", "3", "5"):
        run(int(args[1]))
    else:
        raise SystemExit(2)
