"""Offline export for PINeaCAM's 1.1.12 gesture app. No board required.

Reproduce the vendor LinearSVC 14->4 removal/retraining once on the host.
The full classifier comes directly from clf_dump.npz. No pickle or vendor
Python is executed. Neither the training data nor NumPy ships with the app.
"""

import io
import os
import sys
from pathlib import Path
import tarfile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


sys.path.insert(0, str(ROOT / "app"))
from prepare_model import convert, packed, simple_model


def read_data():
    # Refuse altered input before parsing arrays from a local snapshot.
    sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK/tools"))
    import original_projects

    original_projects.verify(original_projects.snapshot(), {ROOT.name})
    with tarfile.open(original_projects.BACKUP / original_projects.ARCHIVE, "r:gz") as tar:

        def load(filename):
            with tar.extractfile("maixapp/apps/gesture_classifier/" + filename) as f:
                with np.load(io.BytesIO(f.read()), allow_pickle=False) as arr:
                    return dict(arr)

        return load("clf_dump.npz"), load("trainSets.npz")


def export():
    full, data = read_data()
    x, y = data["X"], data["y"]
    assert x.shape == (1917, 40) and np.array_equal(full["classes"], np.arange(14))
    small = simple_model(x, y, full)
    binary = bytearray()
    fixtures = []
    for model in (full, small):
        w = packed(model)
        assert np.isfinite(w).all()
        binary.extend(w.tobytes())
        scores = ((x - model["scaler_mean"]) / model["scaler_std"]) @ model["_W"].T + model["_B"]
        np.testing.assert_allclose(x @ w[:, :40].T + w[:, 40], scores, atol=1e-10)
        # Quantize wrist-relative coordinates to the original 320x224 capture.
        scale = np.tile([320, 224], 20)
        rel = np.rint(x * scale).astype(int)
        scores = ((rel / scale - model["scaler_mean"]) / model["scaler_std"]) @ model[
            "_W"
        ].T + model["_B"]
        confidence = 1 / np.exp(scores - scores.max(axis=1, keepdims=True)).sum(axis=1)
        for label in range(len(w)):
            ids = np.where((scores.argmax(axis=1) == label) & (y == label))[0]
            index = ids[np.argmin(abs(confidence[ids] - 0.85))]
            fixtures.append(
                f"{len(w)} {label} {confidence[index]:.14f} " + " ".join(map(str, rel[index]))
            )
    assert binary == convert(full, data)
    return binary, "\n".join(fixtures) + "\n"


if __name__ == "__main__":
    blob, vectors = export()
    (ROOT / "src").mkdir(exist_ok=True)
    (ROOT / "src/gesture.weights").write_bytes(blob)
    (ROOT / "tests/gesture-cases.txt").write_bytes(vectors.encode("ascii"))
    print(len(blob), "bytes,", len(vectors.splitlines()), "test cases")
