"""Compare in-memory Pillow and Rust transitions. No display, camera or file I/O."""

import argparse
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "native"), str(ROOT / "app")]
import motion
import native_blit as blit


CASES = {
    "opening": ((87, 168), (0.15, 0.34, 0.54, 0.73, 0.92)),
    "returning": ((87, 168), (0.15, 0.37, 0.60, 0.82, 0.99)),
    "paging": (1, (0.11, 0.28, 0.45, 0.62, 0.79, 0.95)),
}


def compare(name, rounds, packed):
    pos, progress = CASES[name]
    prepare = getattr(blit, "prepare_" + name)
    reference = getattr(motion, name)
    pattern = bytes(range(256)) * 3600
    first = Image.frombytes("RGB", (640, 480), pattern)
    second = Image.frombytes("RGB", (640, 480), pattern[::-1])
    del pattern
    a, b = (first.tobytes(), second.tobytes()) if packed else (first, second)
    draw = prepare(a, b, pos)
    max_error = 0
    for p in (0, *progress, 1):
        actual = Image.frombytes("RGB", (640, 480), draw(p))
        diff = ImageChops.difference(actual, reference(first, second, pos, p))
        max_error = max(max_error, *(high for _, high in diff.getextrema()))
    del draw, actual, diff

    setup, frames, rust, pil = [], [], [], []
    for run in range(rounds):
        # Alternate the first implementation to limit warm-cache bias.
        for native in (True, False) if run % 2 else (False, True):
            start = perf_counter()
            if native:
                draw = prepare(a, b, pos)
                setup.append(1000 * (perf_counter() - start))
                for p in progress:
                    tick = perf_counter()
                    draw(p)
                    frames.append(1000 * (perf_counter() - tick))
                del draw
                rust.append(1000 * (perf_counter() - start))
            else:
                for p in progress:
                    reference(first, second, pos, p).tobytes()
                pil.append(1000 * (perf_counter() - start))
    p95 = sorted(frames)[(95 * len(frames) - 1) // 100]
    print(
        f"{name}: {rounds} runs x {len(progress)} frames, "
        f"input={'packed' if packed else 'PIL'}, max channel error={max_error}"
    )
    print(
        f"  Rust setup median {median(setup):.3f} ms, "
        f"frame median {median(frames):.3f} ms, p95 {p95:.3f} ms"
    )
    print(
        f"  Sequence median including setup: Pillow {median(pil):.3f} ms, "
        f"Rust {median(rust):.3f} ms, {median(pil) / median(rust):.2f}x"
    )
    return max_error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--motion", choices=(*CASES, "all"), default="opening")
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument(
        "--packed", action="store_true", help="Provide prepacked RGB inputs to the Rust bridge"
    )
    args = parser.parse_args()
    if not blit.available():
        raise SystemExit(blit.load_error)
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    names = CASES if args.motion == "all" else (args.motion,)
    if max(compare(name, args.rounds, args.packed) for name in names) > 1:
        raise SystemExit("A frame differed from Pillow by more than one channel level")
