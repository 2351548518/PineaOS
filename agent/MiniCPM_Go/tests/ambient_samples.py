"""Replay public fixtures through the actual staggered desktop engine. No camera."""

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "app")]
from pet_samples import layout, canvas
from ambient_sensor import Engine, EVENTS


CASES = {
    "thumb_up.jpg": "thumb",
    "pointing_up.jpg": "point",
    "right_hands.jpg": "palm",
    "victory.jpg": "victory",
    "fist.jpg": "fist",
    "astronaut.png": "smile",
    "coffee.png": "cup",
    "chelsea.png": "cat",
}


def run(folder):
    from maix import image, key, comm

    key.rm_default_listener()
    comm.rm_default_comm_listener()

    def source(name):
        path = folder / name
        assert path.is_file() and not path.is_symlink() and path.stat().st_size < 2048000
        return image.load(str(path), image.Format.FMT_RGB888)

    stamp = [0.0]
    empty = canvas(image)
    engine = Engine(clock=lambda: stamp[0])

    def feed(frame):
        event = engine.step(frame)
        stamp[0] += engine.interval
        assert event is None or event in EVENTS
        return event

    def wave():
        # Move one open palm out and back over the 640x480 input. No disk output.
        tile = source("right_hands.jpg").crop(355, 0, 365, 382).resize(288, 302)
        for x in (38, 96, 186, 232, 182, 95, 38, 38, 38, 38):
            frame = canvas(image, white=True)
            frame.draw_image(x, 90, tile)
            yield frame

    def check(name, expected, frames):
        for _ in range(6):
            feed(empty)
        stamp[0] += 9
        begin = time.monotonic()
        events = [event for frame in frames if (event := feed(frame))]
        ok = events.count(expected) == 1
        print(
            "ambient",
            name,
            "expected",
            expected,
            "got",
            events,
            "ok",
            ok,
            "elapsed_ms",
            round((time.monotonic() - begin) * 1000),
            flush=True,
        )
        return int(not ok)

    try:
        errors = 0
        for name, expected in CASES.items():
            frame = layout(image, source(name))
            errors += check(name, expected, [frame] * 12)
        errors += check("moving_palm", "wave", wave())
        return errors
    finally:
        engine.close()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass public fixture directory")
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    import pet_local

    env = pet_local.environment()
    if env.get("LD_PRELOAD") and env.get("LD_PRELOAD") != os.environ.get("LD_PRELOAD"):
        os.execve(sys.executable, [sys.executable, "-IBu", str(HERE), sys.argv[1]], env)
    sys.exit(run(Path(sys.argv[1])))
