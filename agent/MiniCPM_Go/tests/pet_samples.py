"""On-board replay of public scikit-image fixtures. No camera or display.

python3 -IBu tests/pet_samples.py fixture-dir [mode ...]
Use astronaut.png, chelsea.png, coffee.png, motorcycle_left.png and optionally
a synthetic qr.png. No captures, private files or decoded payloads are needed.
"""

import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "app"))
MODES = (
    "world",
    "cat",
    "memory",
    "hunt",
    "count",
    "segment",
    "face",
    "smile",
    "guess",
    "track",
    "qr",
    "qr_npu",
)


def report(**fields):
    print(json.dumps(fields, ensure_ascii=False, separators=(",", ":")), flush=True)


def load(image, root, name):
    path = root / (name + ".png")
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected fixture " + path.name)
    frame = image.load(str(path), image.Format.FMT_RGB888)
    if frame is None or frame.width() <= 0 or frame.height() <= 0:
        raise ValueError("cannot load " + path.name)
    return frame


def canvas(image, white=False):
    return image.from_bytes(
        640, 480, image.Format.FMT_RGB888, (b"\xff" if white else b"\x50") * 921600, copy=True
    )


def layout(image, src, copies=1, white=False):
    """Fit rectangles without stretching faces or clipping the QR quiet zone."""
    out = canvas(image, white)
    cell = 640 // copies
    scale = min(cell / src.width(), (384 if white else 480) / src.height())
    w, h = int(src.width() * scale), int(src.height() * scale)
    tile = src.resize(w, h)
    for i in range(copies):
        out.draw_image(cell * i + (cell - w) // 2, (480 - h) // 2, tile)
    return out


def stages(image, root, engine):
    # Production engines and models run unchanged. Only the initial wait timers advance.
    mode = engine.mode

    def fixture(name, n=1):
        return layout(image, load(image, root, name), n, white=name == "qr")

    if mode == "world":
        for n in (1, 2, 3):
            yield "astronaut%d" % n, [fixture("astronaut", n)] * 3
    elif mode == "cat":
        yield "chelsea", [fixture("chelsea")] * 3
        for name in ("coffee", "motorcycle_left", "astronaut"):
            yield "control_" + name, [fixture(name)] * 2
    elif mode == "memory":
        coffee = fixture("coffee")
        yield "instruction", [coffee]
        engine.started -= 3
        yield "learn_coffee", [coffee] * 6
        yield "remove_coffee", [fixture("motorcycle_left")] * 3
        yield "recover_coffee", [coffee] * 3
    elif mode == "hunt":
        yield "coffee", [fixture("coffee")] * 3
    elif mode == "count":
        for name in ("coffee", "motorcycle_left"):
            yield "pair_" + name, [fixture(name, 2)] * 3
    elif mode == "segment":
        for name in ("motorcycle_left", "coffee"):
            # draw_seg_mask mutates the input. Give each pass a clean image.
            yield name, (fixture(name) for _ in range(2))
    elif mode in ("face", "smile"):
        astronaut = load(image, root, "astronaut")
        yield "astronaut", [layout(image, astronaut)] * 3
        yield "portrait", [layout(image, astronaut.crop(110, 8, 240, 240))] * 3
    elif mode == "guess":
        for name in ("coffee", "motorcycle_left"):
            yield name, [fixture(name)] * 3
    elif mode == "track":
        tile = load(image, root, "coffee").crop(95, 42, 300, 300).resize(128, 128)

        def at(x):
            img = canvas(image)
            img.draw_image(x - 64, 176, tile)
            return img

        yield "instruction", [at(320)]
        engine.wait -= 3
        yield "lock_coffee", [at(320), at(320)]
        yield "move_left", (at(x) for x in [*range(304, 143, -16), 144, 144])
        yield "move_right", (at(x) for x in [*range(160, 497, 16), 496, 496])
    elif mode in ("qr", "qr_npu"):
        yield "synthetic_qr", [fixture("qr")] * 2


def replay(engine, image, sequence):
    mode = engine.mode
    seen, scores, latency = [], 0, []
    points = boxes = overlays = 0
    for frame in sequence:
        original = frame.to_bytes() if mode == "segment" else None
        start = time.monotonic()
        row = engine.step(frame)
        latency.append(time.monotonic() - start)
        if mode in ("face", "smile"):
            # Exercise the real debounce timer at plausible display cadence.
            time.sleep(0.14)
        if row["score"] not in (0, 1):
            raise ValueError("reward out of range")
        scores += row["score"]
        if "bbox" in row:
            x, y, w, h = row["bbox"]
            if not (0 <= x < x + w <= 640 and 0 <= y < y + h <= 480):
                raise ValueError("out-of-frame box")
            boxes += 1
        for x, y in row.get("points", ()):
            if not (0 <= x < 640 and 0 <= y < 480):
                raise ValueError("out-of-frame point")
        points = max(points, len(row.get("points", ())))
        if mode == "world" and (boxes or points):
            raise ValueError("unexpected person coordinates")
        if original is not None and row.get("preview") is not None:
            overlays += int(row["preview"].to_bytes() != original)
        # QR titles contain a category only. Do not access code payloads here.
        title = row["title"][:40]
        if title not in seen:
            seen.append(title)
    return dict(
        titles=seen,
        frames=len(latency),
        boxes=boxes,
        points=points,
        overlays=overlays,
        rewards=scores,
        mean_ms=round(1000 * sum(latency) / len(latency), 2),
    )


def reached(mode, stage, result, engine):
    """A model miss is an observation, distinct from a crash or invalid API result."""
    if stage == "instruction":
        return True
    if mode == "world":
        return result["rewards"] == 1 and ("约 " + stage[-1] + " 人") in result["titles"][-1]
    if mode == "cat" and stage.startswith("control_"):
        return not result["boxes"]
    if mode == "memory":
        expected = {"learn_coffee": 1, "remove_coffee": 2, "recover_coffee": 3}
        return engine.turn == expected[stage] and (engine.turn != 3 or result["rewards"] == 1)
    if mode == "segment":
        return bool(result["overlays"])
    if mode in ("face", "smile"):
        return result["points"] == (16 if mode == "face" else 5)
    if mode == "track" and stage == "lock_coffee":
        return bool(engine.locked)
    return bool(result["rewards"])


def worker(root, mode):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import image, key, comm

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    import pet_vision, pet_world

    module = pet_vision if mode in pet_vision.MODES else pet_world
    engine = module.Engine(mode)
    try:
        for stage, sequence in stages(image, root, engine):
            data = replay(engine, image, sequence)
            status = "matched" if reached(mode, stage, data, engine) else "miss"
            report(mode=mode, model=engine.model, stage=stage, status=status, **data)
    finally:
        engine.close()


def main(args):
    single = args[:1] == ["--single"]
    args = args[1:] if single else args
    if (
        not args
        or not Path(args[0]).is_dir()
        or any(m not in MODES for m in args[1:])
        or (single and len(args) != 2)
    ):
        raise SystemExit("usage: pet_samples.py fixture-dir [mode ...]")
    root = Path(args[0]).resolve()
    if single:
        try:
            worker(root, args[1])
        except Exception as exc:
            report(mode=args[1], status="error", error=type(exc).__name__, detail=str(exc)[:240])
            return 1
        return 0
    errors = 0
    for mode in args[1:] or MODES:
        if mode in ("qr", "qr_npu") and not (root / "qr.png").is_file():
            report(mode=mode, status="skip", reason="qr.png absent")
            continue
        report(mode=mode, status="start")
        try:
            proc = subprocess.run(
                [sys.executable, "-IBu", str(HERE), "--single", str(root), mode],
                stdin=subprocess.DEVNULL,
                timeout=45,
            )
            if proc.returncode:
                errors += 1
                report(mode=mode, status="failed", returncode=proc.returncode)
        except subprocess.TimeoutExpired:
            errors += 1
            report(mode=mode, status="timeout")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
