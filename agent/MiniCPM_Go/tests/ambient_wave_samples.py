"""Replay a public hand fixture through the board's NPU with a simulated 50 ms clock.

python3 -IBu tests/ambient_wave_samples.py samples
Only the fixed input right_hands.jpg is read. No camera, screen or network I/O.
"""

import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "app")]
from ambient_sensor import Engine
from pet_samples import canvas

STEP_MS = 50
# The first sample starts the timer. Each positive crosses an edge and returns.
WAVES = {
    "100ms": (38, 232, 38),
    "150ms": (232, 38, 96, 232),
    "200ms": (38, 132, 232, 132, 38),
    "250ms": (232, 132, 38, 96, 182, 232),
    "300ms": (38, 96, 186, 232, 182, 95, 38),
    "400ms": (232, 182, 132, 96, 38, 96, 132, 182, 232),
}
CONTROLS = {
    "hold": (132,) * 12,
    "jitter": (132, 137, 129, 139, 132, 127, 134, 126, 132),
    "right": (38, 68, 96, 132, 182, 210, 232, 232, 232),
    "left": (232, 210, 182, 132, 96, 68, 38, 38, 38),
}


def run(folder):
    from maix import image, key, comm

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    path = folder / "right_hands.jpg"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2048000:
        raise ValueError("Expected public right_hands.jpg")
    src = image.load(str(path), image.Format.FMT_RGB888)
    if src is None or src.width() < 720 or src.height() < 382:
        raise ValueError("Unexpected right_hands.jpg dimensions")
    tile = src.crop(355, 0, 365, 382).resize(288, 302)
    blank = canvas(image)
    stamp_ms = 0
    engine = Engine(clock=lambda: stamp_ms / 1000)
    hits = false_positives = duplicates = 0
    costs = []
    try:
        for name, xs in {**WAVES, **CONTROLS}.items():
            # Reset the same engine through a blank observation after a gap.
            stamp_ms += 5000
            engine.step(blank)
            stamp_ms += STEP_MS
            events = []
            for i, x in enumerate(xs):
                frame = canvas(image, white=True)
                frame.draw_image(x, 90, tile)
                start = time.monotonic_ns()
                event = engine.step(frame)
                costs.append((time.monotonic_ns() - start) / 1e6)
                if event == "wave":
                    events.append(i * STEP_MS)
                stamp_ms += STEP_MS
            if name in WAVES:
                hits += bool(events)
                duplicates += max(0, len(events) - 1)
            else:
                false_positives += bool(events)
            print(
                "wave",
                name,
                "frames",
                len(xs),
                "events",
                len(events),
                "simulated_first_ms",
                events[0] if events else "-",
                flush=True,
            )
        print(
            "wave summary",
            "simulated_step_ms",
            STEP_MS,
            "hits",
            f"{hits}/{len(WAVES)}",
            "false_positives",
            f"{false_positives}/{len(CONTROLS)}",
            "duplicates",
            duplicates,
            "real_mean_step_ms",
            round(sum(costs) / len(costs), 2),
            "real_max_step_ms",
            round(max(costs), 2),
            flush=True,
        )
        return int(hits != len(WAVES) or false_positives or duplicates)
    finally:
        engine.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass the public fixture directory")
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    import pet_local

    env = pet_local.environment()
    if env.get("LD_PRELOAD") and env.get("LD_PRELOAD") != os.environ.get("LD_PRELOAD"):
        os.execve(sys.executable, [sys.executable, "-IBu", str(HERE), sys.argv[1]], env)
    sys.exit(run(Path(sys.argv[1])))
