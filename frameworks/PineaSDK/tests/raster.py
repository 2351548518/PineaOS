"""Side-by-side ARM64 pixel and timing check. No drivers, camera, credentials or I/O."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns
import argparse
import contextlib
import mmap


class Synthetic:
    """Never import a hardware adapter. Return an RGB test pattern with zero bytes."""

    def __init__(self):
        self.buffer = bytes(range(256)) * 3600

    def request(self, op, value):
        if op == "model":
            return "vision", "ready"
        if (op, value) == ("ai", "status"):
            return "ready", "cloud\n"
        raise AssertionError("Unexpected device request")

    def media(self, key, w, h, zoom):
        assert key == "@camera" and w * h <= 640 * 480
        return w, h, self.buffer[: w * h * 3]


def runtime(folder, tag):
    spec = spec_from_file_location(tag, folder / "sdk/pinea_runtime.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.ROOT == folder.resolve()
    return module


def draw(page, name, index):
    if name == "camera":
        page.event(5, data=f"frame\n{25 + index % 6}".encode())
    elif name == "human_pose":
        x = index % 65
        rows = [f"frame\n640 480 {28 + index % 13}"]
        for obj in range(5):
            rows.append(
                f"{obj * 108 + x - 35} {40 + obj * 47} 125 192 {810 + obj * 30} {obj} 0||person"
            )
        page.event(5, data="\n".join(rows).encode())


def main(base, candidate, samples):
    assert __debug__ and 16 <= samples <= 500
    pair = [runtime(base, "baseline20"), runtime(candidate, "candidate20")]
    size = 640 * 480 * 3
    for name in ("benchmark", "local_chat", "camera", "human_pose"):
        with contextlib.ExitStack() as stack:
            pages = [stack.enter_context(m.Application(name, adapter=Synthetic())) for m in pair]
            frames = [stack.enter_context(mmap.mmap(-1, size)) for _ in pair]
            for page in pages:
                if name != "benchmark":
                    page.event()
            times = [[], []]
            cpu = [[], []]
            for i in range(8 + samples):
                for j in (i % 2, 1 - i % 2):
                    page = pages[j]
                    draw(page, name, i)
                    start_cpu = process_time_ns()
                    start = perf_counter_ns()
                    pixels = page.frame(borrowed=True)
                    frames[j][:] = pixels
                    del pixels
                    stop = perf_counter_ns()
                    stop_cpu = process_time_ns()
                    if i >= 8:
                        times[j].append((stop - start) / 1e6)
                        cpu[j].append((stop_cpu - start_cpu) / 1e6)
                # bytes comparison outside timers, never touch real image input
                assert frames[0][:] == frames[1][:], (name, "pixel mismatch", i)
            for page in pages:
                assert not page.errors and not page.result and page.labels
                if name in ("human_pose", "camera"):
                    assert page.media_count == samples + 8

            def stats(v):
                return [round(median(v), 3), round(sorted(v)[int(samples * 0.95)], 3)]

            print(
                name,
                samples + 8,
                "equal frames; median/P95 ms",
                *(stats(t) for t in times),
                "CPU median ms",
                *(round(median(t), 3) for t in cpu),
                flush=True,
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--base", type=Path, default=Path("/opt/pineacam/apps16"))
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--samples", type=int, default=48)
    args = p.parse_args()
    if not __debug__:
        raise SystemExit(2)
    main(args.base, args.candidate, args.samples)
