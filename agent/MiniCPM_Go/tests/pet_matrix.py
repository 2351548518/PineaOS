"""Exercise every local engine + RGB preview without opening camera or display."""

from pathlib import Path
import mmap, time, sys, os, json, subprocess

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "app"))
import pet_local as pipeline
import pet_world, pet_vision, pet_peek


def test(mode):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import image, key, comm

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    module = pet_peek if mode == "peek" else pet_vision if mode in pet_vision.MODES else pet_world
    variants = module.MODELS[mode] or (None,)
    fmt = image.Format.FMT_RGB888
    source = image.from_bytes(640, 480, fmt, b'\x29\x1c\x82' * (640 * 480), copy=True)
    with mmap.mmap(-1, pipeline.SIZE) as slot:
        preview = pipeline.Preview(slot, BASE / "native/libpreview.so")
        for model in variants:
            t = time.monotonic()
            engine = module.Engine(mode, model=model)
            try:
                opened = time.monotonic()
                for i in range(4):
                    row = engine.step(source)
                    meta = json.loads(pipeline.metadata(row, 0))
                    preview.write(row.pop("preview", source), module is not pet_world)
                    assert meta["title"] and meta["detail"] and meta["score"] in (0, 1)
                    if i == 0:
                        ready = time.monotonic()
                print(
                    "case",
                    mode,
                    model,
                    round((opened - t) * 1000),
                    round((time.monotonic() - ready) * 1000 / 3),
                    flush=True,
                )
            finally:
                engine.close()
            del engine


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    if sys.argv[1:] == ["--board"]:
        pipeline.health()
        errors = []
        for mode in (*pet_vision.MODES, *pet_world.MODES, *pet_peek.MODELS):
            try:
                subprocess.run(
                    [sys.executable, "-IBu", __file__, mode],
                    env=pipeline.environment(),
                    timeout=24,
                    check=True,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                errors.append(mode)
        if errors:
            raise SystemExit("failed " + str(errors))
    elif len(sys.argv) == 2 and sys.argv[1] in {
        **pet_world.MODES,
        **pet_vision.MODES,
        **pet_peek.MODELS,
    }:
        env = pipeline.environment()
        if env.get("LD_PRELOAD") and os.environ.get("LD_PRELOAD") != env["LD_PRELOAD"]:
            os.execve(sys.executable, [sys.executable, "-IBu", __file__, sys.argv[1]], env)
        test(sys.argv[1])
    else:
        raise SystemExit("Run --board on the idle paired device")
