"""Optional public MediaPipe fixtures on board. No camera or device profile."""

import sys, resource, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pet_samples import layout
from pet_vision import Engine, MODELS

CASES = {
    "thumb_up": "thumb",
    "pointing_up": "point",
    "right_hands": "palm",
    "victory": "victory",
    "fist": "fist",
    "pose": "spread",
}


def run(folder):
    from maix import key, comm, image

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    count = 0
    for name, expected in CASES.items():
        path = folder / (name + ".jpg")
        assert path.is_file() and not path.is_symlink() and path.stat().st_size < 2048000
        src = image.load(str(path), image.Format.FMT_RGB888)
        img = layout(image, src)
        mode = "pose" if name == "pose" else "hand"
        for model in MODELS[mode]:
            engine = Engine(mode, model=model)
            try:
                start = time.monotonic()
                for _ in range(5):
                    row = engine.step(img)
                    time.sleep(0.09)
                ok = row["event"] == expected
                count += not ok
                print(
                    "action", model, name, row["event"], len(row.get("points", ())), ok, flush=True
                )
            finally:
                engine.close()
    return count


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass public fixture directory")
    sys.exit(run(Path(sys.argv[1])))
