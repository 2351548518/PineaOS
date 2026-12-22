"""Opt-in native display test. No interactions with the foreground app."""

import os, sys, time, signal
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "tests")]
from native_live import WRAPPER
from install import APP, BACKUP, STATE, STOCK, digest, install
from activate import idle, wait_home
from device import counts, lamp, state, DEVICE_OPEN, pressed

CHOOSE = b"""
    wanted=APP_UNDER_TEST
    if h.touch.read()[2]:return
    matches=[i for i,item in enumerate(h.apps) if item["id"]==wanted]
    if len(matches)!=1:return
    h.page=matches[0]//8
    h.home()
    cards=[rect for rect,key in h.ui._hits if key==wanted]
    if len(cards)!=1:return
    left,top,right,bottom=cards[0]
    x,y=(left+right)//2,(top+bottom)//2
    if h.ui.tap(x,y)!=wanted or h.touch.read()[2]:return
    if hasattr(h.ui,"target_at"):return  # for 0.13 use qa13_surfaces instead
    h.choose(wanted)
    if not h.confirm or h.confirm['id']!=wanted:return
"""

TEST = b"""
    import settings_surface as adapter
    def emit(label):
        with (STATE/"surface-timing").open("a") as f:
            print(round(time.monotonic()*1000),label,file=f)
    if not (h.confirm.get("native_surface") and h.confirm.get("experimental")):
        emit("ineligible")
        h.home()
        return
    original=adapter.pump
    results=[]
    def timed(*args,**kwargs):
        app=kwargs["app"]
        kwargs["stop_after"]=3.4 if app=="camera" else 2.5
        if app in ("photos","find_blobs"):
            # Only the sensor or empty album receives this isolated test.
            # Do not bind, remap, or inject any input in the host namespace.
            import subprocess
            from pathlib import Path
            testroot=Path(STAGE_NATIVE_DIR)
            prepare=testroot/("settings_probe" if app=="photos" else "camera_probe")
            backend,_=adapter.adapter(app)
            assert backend.available(app) and adapter.trusted(prepare)
            assert b"func-fixture" in prepare.read_bytes()
            pin=backend.PROFILES[app][1] if app=="photos" else backend.PROFILES[app]
            def isolated(mode,fd,link,diagnostics):
                return subprocess.Popen([str(adapter.UNSHARE),"--mount","--propagation","private","--",
                    str(prepare),"offline",str(fd),str(link),app,pin],
                    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},pass_fds=(fd,link),close_fds=True,
                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            kwargs["launcher"]=isolated
        result=original(*args,**kwargs)
        results.append(result)
        return result
    # Exercise the real middle button, use an isolated Back in non-SIGINT apps.
    adapter.pump=timed
    try:
        h.released(320,414,0,0,.10)
    finally:
        adapter.pump=original
        emit("result="+str(results[0] if results else None))
"""


def wrapper(app):
    start = WRAPPER.index(b"    if h.ui.tap(393,188)")
    end = WRAPPER.index(b"    until=time.monotonic()+.65", start)
    code = (
        WRAPPER[:start]
        + CHOOSE.replace(b"APP_UNDER_TEST", repr(app).encode("ascii"))
        + WRAPPER[end:]
    )
    code = code.replace(b"    h.released(470,414,0,0,.10)", TEST)
    code = code.replace(b"STAGE_NATIVE_DIR", repr(str(BASE / "native")).encode("ascii"))
    assert b"h.released(320" in code and b"h.released(470" not in code
    compile(code, "trial", "exec")
    return code


def exercise(app):
    assert os.getuid() == 0
    assert digest(STOCK) == digest(BACKUP / "front.sh")
    assert not (STATE / "stock").exists() and (STATE / "inflight").exists()
    main = APP / "main.py"
    copy = APP / "shell_under_test.py"
    data = main.read_bytes()
    camera = app not in ("settings", "app_store", "photos")
    sources = ("main.py", "desktop_ui.py", "settings_surface.py", "native_return.py")
    if camera:
        sources += ("camera_surface.py",)
    for name in sources:
        assert digest(APP / name) == digest(BASE / "app" / name), "stale " + name
    binaries = (
        ("libcamera_vo.so", "camera_prepare")
        if camera
        else ("libsettings_vo.so", "settings_prepare")
    )
    for name in binaries:
        assert digest(APP / name) == digest(BASE / "native" / name), "stale " + name
    assert not copy.exists()
    go = STATE / "confirm-test"
    tick = STATE / "confirmed-time"
    record = STATE / "surface-timing"
    assert not go.exists()
    tick.unlink(missing_ok=True)
    record.unlink(missing_ok=True)
    code = wrapper(app)
    token = idle()
    install(copy, data)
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
    first = prev = counts()
    started = 0
    low = high = lamp()
    samples = 0
    finish = time.monotonic() + 16
    assert first > 0 and low > 0
    try:
        with DEVICE_OPEN() as fd:
            if pressed(fd.fileno()):
                raise RuntimeError("manual contact")
            go.write_text(str(active[0]))
            while time.monotonic() < finish:
                if pressed(fd.fileno()):
                    raise RuntimeError("manual contact")
                if not started and tick.exists():
                    try:
                        started = int(tick.read_text())
                    except ValueError:
                        pass
                frame = counts()
                light = lamp()
                if started:
                    now = round((time.monotonic_ns() - started) / 1e6)
                    samples += 1
                    low = min(low, light)
                    high = max(high, light)
                    if frame < prev:
                        events.setdefault("gap", now)
                    if light <= 0:
                        events.setdefault("dark", now)
                    if state().endswith(" surface " + app):
                        events.setdefault("visible", now)
                    if "visible" in events and state() == str(active[0]) + " home":
                        events.setdefault("home", now)
                    if record.exists() and (
                        "result=" in record.read_text() or "ineligible" in record.read_text()
                    ):
                        break
                prev = frame
                time.sleep(0.012)
        time.sleep(0.3)
    finally:
        go.unlink(missing_ok=True)
        tick.unlink(missing_ok=True)
        if record.exists():
            print(record.read_text(), flush=True)
        print(
            "transition",
            events,
            "samples",
            samples,
            "pwm",
            low,
            high,
            "added",
            counts() - first,
            flush=True,
        )
    assert "result={" in record.read_text() and "visible" in events
    assert samples > 60 and low > 0 and "gap" not in events and "dark" not in events
    assert active == idle() and (STATE / "inflight").exists() and not (STATE / "stock").exists()
    print("PASS continuous VO and backlight", app, active[0])


if __name__ == "__main__":
    approved = {
        "settings",
        "app_store",
        "photos",
        "camera",
        "classifier",
        "detector",
        "find_blobs",
        "line_tracking",
        "thermal_camera",
        "tof_camera",
    }
    if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in {"--" + i for i in approved}:
        raise SystemExit("Explicit application required")
    exercise(sys.argv[1][2:])
