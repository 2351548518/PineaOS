"""Synthetic offscreen board test. Compare staged compositor with the installed compositor."""

from pathlib import Path
import importlib.util
import sys
import statistics
from time import perf_counter_ns as clock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from timing_layers import scene
import native_blit as fresh


def reference(folder):
    spec = importlib.util.spec_from_file_location("reference_blit", folder / "native_blit.py")
    lib = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lib)
    assert lib.available(), lib.load_error
    return lib


def report(name, old, new, ticks, rounds):
    for p in (0.0, 0.001, *ticks, 0.999, 1.0):
        assert old(p) == new(p), (name, p)
    samples = [[], []]
    for n in range(rounds + 1):
        for p in ticks:
            for i in (n % 2, 1 - n % 2):
                fn = (old, new)[i]
                start = clock()
                fn(p)
                if n:
                    samples[i].append((clock() - start) / 1e6)

    def times(row):
        return f"{statistics.median(row):.3f}/{sorted(row)[(95 * len(row) - 1) // 100]:.3f}"

    print(
        f"{name} identical RGB · {len(samples[0])} frames · median/P95 ms {times(samples[0])} -> {times(samples[1])}",
        flush=True,
    )


def main():
    assert __debug__ and fresh.available(), fresh.load_error
    ref = reference(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/maixapp/apps/pinea_desk"))
    pages, icons, wall, header = scene()
    layers = (icons[0].tobytes(), icons[1].tobytes(), wall.tobytes())
    ticks = (0.025, 0.095, 0.22, 0.34, 0.5, 0.61, 0.71, 0.795, 0.84, 0.883, 0.954, 0.983)
    for d in (-1, 1):
        report(
            f"slide({d})",
            *(lib.prepare_paging(*pages, d, header=header, layers=layers) for lib in (ref, fresh)),
            ticks,
            5,
        )
    for point in ((0, 0), (87, 168), (552, 305), (639, 479), None):
        report(
            f"open({point})",
            *(lib.prepare_opening(*pages, point) for lib in (ref, fresh)),
            ticks,
            3,
        )
    report("close", *(lib.prepare_returning(*pages, (552, 305)) for lib in (ref, fresh)), ticks, 4)


if __name__ == "__main__":
    main()
