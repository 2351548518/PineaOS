"""Keep an idle shell in RAM while one verified app owns the physical display.

A long press still starts the original, unmodified app with its own VO, input
and listeners. No frame, overlay, input injection or PWM access is needed.
"""

import os
import select
import signal
import subprocess
import time

import native_return as hardware
import pacing
import registry
import session


PYTHON = "/usr/local/bin/python3"
ENTRIES = {"benchmark": "main.py", "imu_ahrs": "main.py", "settings": "settings"}

# A fresh, isolated interpreter installs the same parent-death guard as the
# session manager. Never run a Python preexec_fn in the threaded Maix runtime.
# The app itself cannot start until the old physical devices are released.
_PREPARE = """
import ctypes, os, signal, sys
if ctypes.CDLL(None).prctl(1,signal.SIGTERM,0,0,0) or os.getppid()!=int(sys.argv[1]):
    os._exit(126)
os.write(1,b'R')
if os.read(0,1)!=b'G':
    os._exit(126)
os.dup2(2,0)
os.dup2(2,1)
os.umask(0o022)
os.execv(sys.argv[2],sys.argv[2:])
"""


def _pinned(name):
    entry = ENTRIES[name]
    if name == "settings":
        if not hardware.supported():
            return False
    elif not session.verified(name):
        return False
    with (session.APPS / "app.info").open(encoding="utf-8-sig", errors="replace") as fp:
        # Don't override another declared entry, including a vendor wrapper.
        entries = [
            fields.get("exec") for app_id, fields in registry._sections(fp) if app_id == name
        ]
    return entries == [entry]


def _quiet():
    state = hardware.STATE
    return (
        (state / "inflight").is_file()
        and not hardware.NEXT.exists()
        and not any(
            (state / name).exists() for name in ("disable-retained", "stock", "activity.json")
        )
        and not hardware.enabled()
    )


def _admit(host, item):
    name = item["id"]
    return (
        item.get("compat") is True
        and name in ENTRIES
        and not host.ending
        and getattr(host, "uart_rebound", False) is not True
        and host.current is None
        and not host.standby.paused
        and _quiet()
        and (pacing.snapshot().get("available") or 0) >= 192
        and _pinned(name)
    )


def _prepare(name):
    path = session.APPS / name / ENTRIES[name]
    command = [str(path)] if name == "settings" else [PYTHON, "-B", str(path)]
    return subprocess.Popen(
        [PYTHON, "-I", "-S", "-B", "-c", _PREPARE, str(os.getpid()), *command],
        cwd=str(path.parent),
        start_new_session=True,
        close_fds=True,
        bufsize=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def _resume(host, display, touchscreen, comm, key):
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
    if not (hardware.STATE / "strict-uart").exists():
        host.merged = pacing.coalesce_listener(set(os.listdir("/proc/self/task")) - before)
    host.standby.after = time.monotonic() + 0.5
    host.ending = False


def _finished(child, app):
    # A pidfd wakes immediately on exit without a fixed frame-sized polling
    # delay. Older kernels still get a bounded fallback. A service stop must
    # reach the active foreground even though it runs in its own session.
    fd = None
    if hasattr(os, "pidfd_open"):
        try:
            fd = os.pidfd_open(child.pid)
        except (OSError, TypeError):
            pass
    try:
        while child.poll() is None:
            if app.need_exit():
                child.send_signal(signal.SIGINT)
                child.wait()
                return False
            if fd is not None:
                select.select([fd], [], [], 0.25)
            else:
                time.sleep(0.025)
        return child.returncode in (0, -signal.SIGINT)
    finally:
        if fd is not None:
            os.close(fd)


def try_visit(host, update, item):
    """False permits ordinary handoff. Once shutdown starts, never replay it."""
    consumed = False
    try:
        if not _admit(host, item):
            return False
        from maix import key, comm, display, touchscreen

        if not (
            hasattr(key, "add_default_listener")
            and hasattr(comm, "add_default_comm_listener")
            and hasattr(key, "rm_default_listener")
            and hasattr(comm, "rm_default_comm_listener")
        ):
            return False
        name = item["id"]
        with _prepare(name) as child:
            if (
                not select.select([child.stdout], [], [], 1)[0]
                or child.stdout.read(1) != b"R"
                or not _quiet()
                or not _pinned(name)
            ):
                return False
            host.standby.close()
            update("leaving " + name)
            consumed = host.ending = True
            comm.rm_default_comm_listener()
            host.uart_released = True
            key.rm_default_listener()
            host.touch.close()
            host.touch = None
            host.touch_wait_fd = None
            host.screen = None
            if not hardware.released() or hardware.NEXT.exists() or host.app.need_exit():
                return True
            update("exclusive " + name)
            if child.stdin.write(b"G") != 1:
                return True
            child.stdin.close()
            if (
                not _finished(child, host.app)
                or hardware.NEXT.exists()
                or host.app.need_exit()
                or not hardware.released()
            ):
                return True
        update("returning " + name)
        _resume(host, display, touchscreen, comm, key)
        return True
    except (ImportError, OSError, ValueError, RuntimeError, AttributeError):
        return consumed
