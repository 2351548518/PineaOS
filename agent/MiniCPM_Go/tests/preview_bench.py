"""Verify the installed NEON preview against an independent test pattern."""

from pathlib import Path
import sys, statistics, time, mmap

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "app"))
from pet_local import Preview, SIZE
from maix import image, comm, key

comm.rm_default_comm_listener()
key.rm_default_listener()


def run():
    source = bytes(range(256)) * 3600
    img = image.from_bytes(640, 480, image.Format.FMT_RGB888, source, copy=True)
    with mmap.mmap(-1, SIZE) as slot:
        proc = Preview(slot, root / "native/libpreview.so")
        for reflected in (True, False):
            proc.write(img, reflected)
            for y in range(0, 240, 13):
                for x in range(320):
                    for c in range(3):
                        i = (y * 1280 + 2 * (319 - x if reflected else x)) * 3 + c
                        expected = (
                            source[i] + source[i + 3] + source[i + 1920] + source[i + 1923] + 2
                        ) // 4
                        assert slot[(y * 320 + x) * 3 + c] == expected

        def sdk():
            slot[:] = img.resize(320, 240).to_bytes(copy=False)

        for name, fn in (
            ("sdk", sdk),
            ("neon", lambda: proc.write(img, False)),
            ("mirror", lambda: proc.write(img, True)),
        ):
            samples = []
            for i in range(105):
                t = time.perf_counter_ns()
                fn()
                samples.append((time.perf_counter_ns() - t) / 1e6)
            print(name, round(statistics.median(samples[5:]), 3), "ms", flush=True)


if __name__ == "__main__":
    run()
