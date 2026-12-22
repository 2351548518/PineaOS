"""MaixCAM2 Settings fast return. One foreground, sequential hardware ownership."""

import os
from pathlib import Path
import stat
import subprocess
import time

import pacing
from exclusive_pet import APPS, STATE, NEXT, _key, _pinned_settings, enabled

SETTINGS = APPS / "settings" / "settings"
VO = Path("/proc/ax_proc/vo/layer_status")
PWM = Path("/sys/class/pwm/pwmchip0/pwm3")
TOUCH = "/dev/input/event1"


def supported(path=SETTINGS):
    if path.resolve() != path:
        return False
    base = path.parent.stat()
    meta = path.stat()
    return (
        not base.st_uid
        and not base.st_mode & 0o022
        and stat.S_ISREG(meta.st_mode)
        and not meta.st_uid
        and not meta.st_gid
        and stat.S_IMODE(meta.st_mode) in (0o755, 0o775)
        and meta.st_nlink == 1
        and _pinned_settings(path, _key(meta))
    )


def eligible():
    """The official launcher remains the fallback for changed and unknown binaries."""
    try:
        from maix import key, comm

        available = pacing.snapshot().get("available")
        return (
            (STATE / "inflight").is_file()
            and not (STATE / "stock").exists()
            and not NEXT.exists()
            and not enabled()
            and (available or 0) >= 192
            and hasattr(key, "add_default_listener")
            and hasattr(comm, "add_default_comm_listener")
            and supported()
        )
    except (OSError, ValueError, RuntimeError, ImportError):
        return False


def free():
    # Never open another display if the first video layer is still present.
    layers = VO.read_text()
    if " layer0 info " in layers or " layer30 info " in layers:
        return False
    for item in Path("/proc/self/fd").iterdir():
        try:
            if os.readlink(item) == TOUCH:
                return False
        except FileNotFoundError:
            continue
    return True


def released(timeout=0.28):
    end = time.monotonic() + timeout
    while True:
        if free():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.015)


def visit(host, update):
    """Consume one Settings approval. Once dispatched, never relaunch on failure."""
    from maix import key, comm, display, touchscreen

    host.standby.close()
    update("leaving settings")
    # Stop auxiliary listeners BEFORE dropping the display so the old page
    # stays visible while they drain. A full destructor, not just close(), is
    # required for the SDK to tear down its VO pool and PWM registration.
    host.ending = True
    try:
        comm.rm_default_comm_listener()
        host.uart_released = True
        key.rm_default_listener()
        host.touch.close()
        host.touch = None
        host.touch_wait_fd = None
        host.screen = None
        if NEXT.exists() or not released() or not supported():
            return False
        update("exclusive settings")
        with subprocess.Popen(
            [str(SETTINGS)],
            cwd=str(SETTINGS.parent),
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as child:
            status = child.wait()
        if NEXT.exists() or status or not released():
            return False
        update("returning settings")
        host.app.set_exit_flag(False)
        host.screen = display.Display(width=640, height=480)
        host.touch = touchscreen.TouchScreen()
        host.touch_wait_fd = host.find_touch_fd()
        host.wait_lift = True
        host.confirm = None
        host.home()
        before = set(os.listdir("/proc/self/task"))
        host.uart_rebound = True
        comm.add_default_comm_listener()
        host.uart_released = False
        key.add_default_listener()
        if not (STATE / "strict-uart").exists():
            host.merged = pacing.coalesce_listener(set(os.listdir("/proc/self/task")) - before)
        host.standby.after = time.monotonic() + 0.5
        host.ending = False
        return True
    except (OSError, ValueError, RuntimeError):
        return False
