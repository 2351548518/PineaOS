"""Measure Python-side NV21 stamping, never access the camera or recordings."""

import statistics, sys, time, tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
import capture_adapter as cap


def measure(w, h):
    raw = bytes(range(256)) * (w * h * 3 // 512)
    assert len(raw) == w * h * 3 // 2
    rows = cap._stamp_rows("2026-12-20  10:20:30", w, h)
    y = b''.join(chunk for _, chunk in rows[:32])

    def old():
        data = bytearray(raw)
        for i in range(32):
            start = (h - 54 + i) * w + 20
            data[start : start + 264] = y[i * 264 : (i + 1) * 264]
        for i in range(16):
            start = (h + (h - 54) // 2 + i) * w + 20
            data[start : start + 264] = b"\x80" * 264
        return bytes(data)

    def new():
        return cap._stamped(raw, rows, len(raw))

    assert old() == new()
    for fn in old, new, new, old:
        fn()
        samples = []
        for _ in range(20):
            start = time.thread_time_ns()
            fn()
            samples.append((time.thread_time_ns() - start) / 1e6)
        tracemalloc.start()
        fn()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        print(
            w,
            h,
            fn.__name__,
            "median_cpu_ms",
            round(statistics.median(samples), 3),
            "peak_bytes",
            peak,
            flush=True,
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    for row in ((1280, 720), (1920, 1080)):
        measure(*row)
