"""Real SDK training with generated pixels, private temporary model directory, no camera."""

from pathlib import Path
import tempfile, sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / "PineaSDK/app"),
    str(ROOT / "self_learn_classifier/app"),
    str(ROOT.parent / "desk/tools"),
]
from verify_buddy import maintenance
import learning_adapter as driver


def run(work):
    from maix import image

    driver._STORE = work / "private"
    driver._LEGACY = work / "nonexistent.bin"
    app = driver.LearningAdapter()
    try:
        app._image = image
        app._load(None)

        def apply(op):
            assert app.request("learn_prepare", op) == ("learning", "prepared")
            result = app.request("learn_commit", op)
            assert result[1] not in ("failed", "error", "denied"), (op, app.error)
            return result[1]

        def synthetic(k, n):
            rgb = (b"\xe0\x40\x22", b"\x10\x80\xcf")
            colors = rgb if k == 0 else rgb[::-1]
            row = (colors[0] * (45 + n) + colors[1] * (35 - n)) * 8
            app._frame = image.from_bytes(640, 480, image.Format.FMT_RGB888, row * 480, copy=True)

        for k in range(2):
            synthetic(k, 0)
            assert apply("class") == "class"
        for k in range(2):
            for n in (1, 2, 3):
                synthetic(k, n)
                assert apply("sample") == "sample"
        assert app._detector.class_num() == 2 and app._detector.sample_num() == 6
        result = apply("train")
        assert result in ("train", "unchanged")
        assert len(list(app._objects(app._frame))) >= 2
        apply("clear")
        assert app._detector.class_num() == 0
        apply("undo")
        assert app._detector.class_num() == 2
        print("Synthetic training", result, "2 classes, 6 samples, inference + clear + undo OK")
    finally:
        app.close()


if __name__ == "__main__":
    with maintenance(), tempfile.TemporaryDirectory(prefix="pinea-training-", dir="/run") as root:
        run(Path(root))
