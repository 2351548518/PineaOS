"""Idle-only AR24 check. Compare static shell artwork in place, export no pixels."""

import mmap
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PAN = Path("/sys/class/graphics/fb0/pan")
W, H = 640, 480


def page():
    return {"0,0": 0, "0,640": W * H}[PAN.read_text().strip()]


def check():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
    from verify_buddy import maintenance
    from activate import idle
    from idle_display import counters
    from device import state, lamp, BUSY, PENDING, only
    from gestures import DEVICE, verify, pressed, dispatch, path_for
    from desktop_ui import Desktop
    from quick_panel import render_rgb

    config = Path("/boot/board").read_text().splitlines()
    assert {"id=maixcam2", "disp_flip=1", "disp_mirror=0"} <= set(config)
    # Only the invariant title, without metrics, foreground labels or user data.
    title = render_rgb(Desktop(), [], metrics={})[0]
    reference = []
    for x in range(20, 142):
        for y in range(20, 60):
            i = (y * W + x) * 3
            reference.append((x, y, 0xFF000000 | int.from_bytes(title[i : i + 3], "big")))
    partial = []
    errors = []
    with maintenance(), open(DEVICE, "r+b", buffering=0) as touch, open("/dev/fb0", "rb") as fb:
        token = idle()
        pid = token[0]
        fd = touch.fileno()
        verify(fd)
        assert not counters(pid)[4] and page() == 0

        def ready(label):
            return (
                state() == f"{pid} {label}"
                and not PENDING.exists()
                and not BUSY.exists()
                and lamp() > 0
            )

        def wait(label):
            for _ in range(45):
                assert not pressed(fd)
                if ready(label):
                    time.sleep(0.16)
                    assert ready(label) and not pressed(fd) and only("pinea_desk") == token
                    return
                time.sleep(0.03)
            raise RuntimeError("Timed out waiting for " + label)

        with mmap.mmap(fb.fileno(), W * H * 8, access=mmap.ACCESS_READ) as buf:
            words = memoryview(buf).cast("I")

            def sample():
                assert pressed(fd)
                a = counters(pid)
                rows = a[4]
                if not 12 <= rows <= 444:
                    return
                off = page() + 320 * H
                ends = words[off] >> 24, words[off + H - 1] >> 24
                if a == counters(pid) and off == page() + 320 * H:
                    partial.append((rows, *ends))

            try:
                dispatch(fd, path_for((330, 9, 330, 235)), 0.72, lambda: ready("home"), sample)
                wait("settings")
                try:
                    assert counters(pid)[4] == H
                    off = page()
                    for fy, fx in ((False, False), (True, False), (False, True), (True, True)):
                        errors.append(
                            sum(
                                words[off + (W - 1 - x if fx else x) * H + (H - 1 - y if fy else y)]
                                != c
                                for x, y, c in reference
                            )
                        )
                    assert off == page()
                finally:
                    if ready("settings") and not pressed(fd):
                        dispatch(
                            fd,
                            path_for((306, 469, 306, 270)),
                            0.66,
                            lambda: ready("settings"),
                            sample,
                        )
                        wait("home")
            finally:
                words.release()
        assert page() == 0 and not counters(pid)[4]
        print(
            "title mismatches upright / vertical / horizontal / both", errors, "of", len(reference)
        )
        print("partial (rows, alpha at top, alpha at bottom)", partial)
        assert errors[0] == 0 and min(errors[1:]) > 500
        heights = [r for r, _, _ in partial]
        assert len(heights) >= 4 and min(heights) < 180 and max(heights) > 260
        assert any(a < b for a, b in zip(heights, heights[1:]))
        assert any(a > b for a, b in zip(heights, heights[1:]))
        assert all(top == 255 and bottom == r * 93 // H for r, top, bottom in partial)
        print("PASS upright title, top-anchored open/close, AR24 cleared, home")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle"]:
        raise SystemExit("Use --idle on the paired board")
    check()
