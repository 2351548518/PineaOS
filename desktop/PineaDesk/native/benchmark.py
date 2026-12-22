"""Compare complete synthetic animation sequences including RGB serialization."""

from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import motion
import native_blit as blit


def run(original, prepare, a, b, position, progress, repeats=7):
    draw = prepare(a, b, position)
    max_error = 0
    for p in progress:
        frame = Image.frombytes("RGB", (640, 480), draw(p))
        diff = ImageChops.difference(frame, original(a, b, position, p))
        max_error = max(max_error, *[high for _, high in diff.getextrema()])
    if max_error > 1:
        raise RuntimeError(f"{original.__name__} channel mismatch: {max_error}")
    del draw, diff, frame
    pil_ms, native_ms = [], []
    for _ in range(repeats):
        start = perf_counter()
        for p in progress:
            original(a, b, position, p).tobytes()
        pil_ms.append((perf_counter() - start) * 1000)
        start = perf_counter()
        draw = prepare(a, b, position)
        for p in progress:
            draw(p)
        del draw
        native_ms.append((perf_counter() - start) * 1000)
    print(
        f"{original.__name__}: {len(progress)} frames, max channel difference {max_error}, "
        f"PIL {median(pil_ms):.2f} ms, Rust {median(native_ms):.2f} ms, "
        f"{median(pil_ms) / median(native_ms):.2f}x"
    )


if __name__ == "__main__":
    if not blit.available():
        raise SystemExit(blit.load_error)
    data = bytes(range(256)) * 3600
    first = Image.frombytes("RGB", (640, 480), data)
    second = Image.frombytes("RGB", (640, 480), data[::-1])
    del data
    run(
        motion.returning,
        blit.prepare_returning,
        first,
        second,
        (95, 166),
        (0.15, 0.37, 0.60, 0.82, 0.99),
    )
    run(motion.paging, blit.prepare_paging, first, second, 1, (0.11, 0.28, 0.45, 0.62, 0.79, 0.95))
