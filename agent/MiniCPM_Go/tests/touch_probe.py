"""Hardware test. Must hold the exclusive grab through both press and release."""

import sys, os, fcntl, time, glob, signal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from gestures import DEVICE, EVIOCGRAB, verify, pressed, dispatch


def owners():
    return {
        Path(p).parts[2]
        for p in glob.glob("/proc/[0-9]*/fd/*")
        if os.path.realpath(p) == DEVICE and Path(p).parts[2] != str(os.getpid())
    }


def idle():
    ps = owners()
    return len(ps) == 1 and Path("/proc", next(iter(ps)), "comm").read_text().strip() == "launcher"


def probe():
    assert idle(), "only run when launcher is idle"
    from maix import touchscreen

    ts = touchscreen.TouchScreen()
    files = [
        int(Path(p).name) for p in glob.glob("/proc/self/fd/*") if os.path.realpath(p) == DEVICE
    ]
    assert len(files) == 1, files
    fd = files[0]
    verify(fd)
    assert not pressed(fd) and idle()
    write = os.open(DEVICE, os.O_WRONLY | os.O_NONBLOCK)

    def timeout(*args):
        raise TimeoutError("test ended")

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(2)
    fcntl.ioctl(fd, EVIOCGRAB, 1)
    try:
        received = []

        def observe():
            v = ts.read()
            if v[2]:
                received.append(tuple(v[:2]))

        dispatch(write, [(108, 182)], 0.125, observe=observe)
        time.sleep(0.06)
        lifted = not ts.read()[2]
        dispatch(write, [(213, 228), (213, 280), (213, 326), (213, 380)], 0.4, observe=observe)
        time.sleep(0.08)
        assert not pressed(fd)
        for _ in range(12):
            up = not ts.read()[2]
            if up:
                break
            time.sleep(0.015)
        print("tap released", lifted, "samples", received, "end released", up)
        assert lifted and up and (182, 371) in received
    finally:
        fcntl.ioctl(fd, EVIOCGRAB, 0)
        os.close(write)
        signal.alarm(0)
    print("exclusive test released")


if __name__ == "__main__":
    probe()
