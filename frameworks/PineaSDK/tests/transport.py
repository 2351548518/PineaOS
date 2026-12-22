"""In-process render and synchronous shared-buffer copy, no actual frame capture."""

from pathlib import Path
import statistics, sys, time, mmap, ctypes as C

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "candidate/sdk"))
from pinea_runtime import Application


def main():
    samples = [[], []]
    copy = [[], []]
    size = 640 * 480 * 3
    with Application("benchmark") as page, mmap.mmap(-1, size) as frame:
        original = page.frame()
        for i in range(96):
            for mode in (i % 2, 1 - i % 2):
                t = time.monotonic_ns()
                view = page.frame(borrowed=bool(mode))
                frame[: len(view)] = view
                end = time.monotonic_ns()
                if i % 20 == 0:
                    assert frame[:] == original
                if i >= 8:
                    samples[mode].append((end - t) / 1e6)
                del view
                pointer = page.lib.pd_frame(page.handle, page.raster)
                t = time.monotonic_ns()
                view = (
                    memoryview((C.c_ubyte * size).from_address(pointer)).cast("B")
                    if mode
                    else C.string_at(pointer, size)
                )
                frame[: len(view)] = view
                end = time.monotonic_ns()
                if i >= 8:
                    copy[mode].append((end - t) / 1e6)
                del view
        assert not page.errors
    for k, data in [("render+copy", samples), ("copy", copy)]:
        print(
            k,
            "median ms / P95 ms",
            [
                (round(statistics.median(row), 3), round(sorted(row)[int(0.95 * len(row))], 3))
                for row in data
            ],
        )


if __name__ == "__main__":
    main()
