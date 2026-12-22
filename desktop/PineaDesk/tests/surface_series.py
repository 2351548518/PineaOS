"""Same-desktop sequence. Use only when board is idle and all listed previews authorized."""

import os, sys, signal, time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "tests")]
from settings_surface_cycle import wrapper, WRAPPER
from activate import idle, wait_home
from install import APP, STATE, digest, install
from device import counts, lamp, state, DEVICE_OPEN, pressed

NAMES = (
    "settings",
    "app_store",
    "photos",
    "classifier",
    "detector",
    "line_tracking",
    "camera",
    "find_blobs",
    "thermal_camera",
    "tof_camera",
    "settings",
)


def build():
    init = WRAPPER.split(b"    if h.ui.tap")[0]
    single = (
        wrapper("settings").split(b"    ticket.unlink()\n")[1].split(b"\nrun(exercise)")[0].decode()
    )
    single = single.replace("wanted='settings'", "wanted=selected")
    single = single.replace(
        'kwargs["stop_after"]=3.4 if app=="camera" else 2.5',
        'kwargs["stop_after"]=3.2 if app=="camera" else 2.6 if app in ("photos","find_blobs") else 1.7',
    )
    return (
        init.decode()
        + """
    import re
    def mem():
        data=Path("/proc/ax_proc/mem_cmm_info").read_text()
        return int(re.search(r'total size=.*?used=(\\d+)KB',data)[1])
    def log(*values):
        with (STATE/"series").open("a") as f:print(*values,file=f,flush=True)
    before_mem=mem()
    log("initial",before_mem)
    for name in """
        + repr(NAMES)
        + """:
        if h.ending or not h.touch or h.touch.read()[2] or h.error:break
        before=time.monotonic()
        if not one(h,name):
            log("FAIL",name)
            if not h.ending:h.home()
            return
        time.sleep(.3)
        after_mem=mem()
        if after_mem>before_mem+512:
            log("FAIL retained hardware memory",name,after_mem)
            return
        log("OK",name,after_mem,round((time.monotonic()-before)*1000))
    else:log("PASS",os.getpid())

def one(h,selected):
"""
        + single
        + """
    return bool(results and not h.ending and not h.error)
run(exercise)
"""
    ).encode()


def test():
    assert os.getuid() == 0 and (STATE / "inflight").exists()
    for f in ("main.py", "settings_surface.py", "camera_surface.py", "desktop_ui.py"):
        assert digest(APP / f) == digest(BASE / "app" / f)
    for f in ("libsettings_vo.so", "settings_prepare", "camera_prepare", "libcamera_vo.so"):
        assert digest(APP / f) == digest(BASE / "native" / f)
    main = APP / "main.py"
    copy = APP / "shell_under_test.py"
    report = STATE / "series"
    go = STATE / "confirm-test"
    assert not copy.exists() and not go.exists()
    report.unlink(missing_ok=True)
    code = build()
    compile(code, "series", "exec")
    token = idle()
    data = main.read_bytes()
    install(copy, data)
    try:
        install(main, code)
        assert idle() == token
        (STATE / "inflight").unlink()
        os.kill(token[0], signal.SIGINT)
        active = wait_home(token)
    finally:
        if main.read_bytes() == code:
            install(main, data)
        copy.unlink(missing_ok=True)
    assert idle() == active
    first = prev = counts()
    pwm = lamp()
    assert first > 0 and pwm > 0
    checks = 0
    end = time.monotonic() + 90
    try:
        with DEVICE_OPEN() as fd:
            assert not pressed(fd.fileno())
            go.write_text(str(active[0]))
            while time.monotonic() < end:
                now = counts()
                assert now >= prev and lamp() == pwm and not pressed(fd.fileno())
                checks += 1
                prev = now
                if report.exists() and any(k in report.read_text() for k in ["PASS", "FAIL"]):
                    break
                time.sleep(0.017)
    finally:
        go.unlink(missing_ok=True)
        if report.exists():
            print(report.read_text(), flush=True)
        print("samples", checks, "pwm", pwm, "frames", prev - first, flush=True)
    assert "PASS " + str(active[0]) in report.read_text() and idle() == active


if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] == ["--all-previews"]
    test()
