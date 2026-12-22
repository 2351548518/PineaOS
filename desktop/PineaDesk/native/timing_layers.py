"""Compare prepacked moving grids and fixed-wallpaper paging without a display."""

import argparse
import statistics
from time import perf_counter
from PIL import Image, ImageChops, ImageDraw
import native_blit as blit


def scene():
    size = (640, 265)
    wall = Image.frombytes("RGB", size, (bytes(range(256)) * 1988)[: 640 * 265 * 3])
    header = bytes([8, 95, 131]) * (640 * 122)
    pages, icons = [], []
    for page in (0, 1):
        grid = Image.new("RGBA", size)
        draw = ImageDraw.Draw(grid)
        for i in range(8):
            x, y = 45 + i % 4 * 150, 8 + i // 4 * 136
            color = (page * 140, i * 30, 250 - i * 20, 255)
            draw.rounded_rectangle((x, y, x + 76, y + 76), 22, color)
            draw.ellipse((x + 14, y + 12, x + 62, y + 64), (12, 102, 249, 137))
            for j in range(9):
                pos = x - 7 + j * 10
                draw.rectangle((pos, y + 84, pos + 7, y + 104), (250, 248, 244, 127 + 15 * j))
        frame = Image.new("RGB", (640, 480), (22, 43, 65))
        frame.paste(wall, (0, 122))
        frame.paste(grid, (0, 122), grid)
        ImageDraw.Draw(frame).rectangle((300 + page * 20, 421, 312 + page * 20, 431), "white")
        pages.append(frame.tobytes())
        icons.append(grid)
    return pages, icons, wall, header


def main(count):
    pages, icons, wall, header = scene()
    layers = (icons[0].tobytes(), icons[1].tobytes(), wall.tobytes())

    def render(p):
        t = blit._smooth(p)
        offset = round(640 * t)
        target = Image.frombytes("RGB", (640, 480), pages[int(t >= 0.5)])
        target.paste(Image.frombytes("RGB", (640, 122), header))
        fixed = wall.copy()
        fixed.paste(icons[0], (-offset, 0), icons[0])
        fixed.paste(icons[1], (640 - offset, 0), icons[1])
        target.paste(fixed, (0, 122))
        dock = (0, 397, 640, 474)
        target.paste(Image.blend(docks[0], docks[1], t), dock)
        return target.tobytes()

    docks = [Image.frombytes("RGB", (640, 77), frame[397 * 1920 : 474 * 1920]) for frame in pages]
    tests = {
        "rust_packed": lambda: blit.prepare_paging(*pages, 1, header=header),
        "rust_layers": lambda: blit.prepare_paging(*pages, 1, header=header, layers=layers),
        "pillow_layers": lambda: render,
    }
    ticks = (0.025, 0.095, 0.22, 0.5, 0.71, 0.983)
    native = tests["rust_layers"]()
    for p in (0, *ticks, 1):
        a, b = render(p), native(p)
        if a[122 * 1920 : 387 * 1920] != b[122 * 1920 : 387 * 1920]:
            raise RuntimeError(f"Unexpected wallpaper or grid pixels at {p}")
        if a != b:
            images = [Image.frombytes("RGB", (640, 480), frame) for frame in (a, b)]
            diff = ImageChops.difference(*images)
            if max(v for _, v in diff.getextrema()) > 1:
                raise RuntimeError(f"Unexpected header or dock at {p}")
    del a, b, native
    print("PASS exact wallpaper and grid pixels", flush=True)
    times = {name: [] for name in tests}
    setup = {name: [] for name in tests}
    for i in range(count):
        for name in tests if i % 2 else reversed(tests):
            start = perf_counter()
            draw = tests[name]()
            setup[name].append((perf_counter() - start) * 1000)
            for p in ticks:
                start = perf_counter()
                draw(p)
                times[name].append((perf_counter() - start) * 1000)
            del draw
    for name, samples in times.items():
        p95 = sorted(samples)[(95 * len(samples) - 1) // 100]
        print(
            f"{name} n={len(samples)} setup={statistics.median(setup[name]):.3f}ms "
            f"frame={statistics.median(samples):.3f}ms p95={p95:.3f}ms"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100:
        parser.error("Choose 1 to 100 rounds")
    if not blit.available():
        raise SystemExit(blit.load_error)
    main(args.rounds)
