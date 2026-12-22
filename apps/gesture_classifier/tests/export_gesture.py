"""Offline export for PINeaCAM's 1.1.12 gesture app. No board required.

Reproduce the vendor LinearSVC 14->4 removal/retraining once on the host.
The full classifier comes directly from clf_dump.npz. No pickle or vendor
Python is executed. Neither the training data nor NumPy ships with the app.
"""

import io
import os
from pathlib import Path
import tarfile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def read_data():
    # Refuse altered input before parsing arrays from a local snapshot.
    import sys

    sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK/tools"))
    import original_projects

    original_projects.verify(original_projects.snapshot(), {ROOT.name})
    with tarfile.open(original_projects.BACKUP / original_projects.ARCHIVE, "r:gz") as tar:

        def load(filename):
            with tar.extractfile("maixapp/apps/gesture_classifier/" + filename) as f:
                with np.load(io.BytesIO(f.read()), allow_pickle=False) as arr:
                    return dict(arr)

        return load("clf_dump.npz"), load("trainSets.npz")


def simple_model(x, y, full):
    mask = y < 4
    x, y = x[mask], y[mask]
    mean, std = x.mean(axis=0), x.std(axis=0)
    x = (x - mean) / std
    c, lr = float(full["C"]), float(full["learning_rate"])
    weights = np.zeros((4, 40))
    biases = np.zeros(4)
    for label in range(4):
        w, b = weights[label], 0.0
        direction = np.where(y == label, 1, -1)
        for _ in range(int(full["max_iter"])):
            support = direction * (x @ w + b) < 1
            if support.any():
                w -= lr * (2 * w / len(x) - c * (x[support].T @ direction[support]))
                b += lr * c * direction[support].sum()
        biases[label] = b
    return {"scaler_mean": mean, "scaler_std": std, "_W": weights, "_B": biases}


def packed(model):
    # Fold the StandardScaler into each row's weights and intercept.
    w = model["_W"] / model["scaler_std"]
    b = model["_B"] - w @ model["scaler_mean"]
    return np.column_stack((w, b)).astype("<f8")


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
    return binary, "\n".join(fixtures) + "\n"


if __name__ == "__main__":
    blob, vectors = export()
    (ROOT / "src").mkdir(exist_ok=True)
    (ROOT / "src/gesture.weights").write_bytes(blob)
    (ROOT / "tests/gesture-cases.txt").write_bytes(vectors.encode("ascii"))
    print(len(blob), "bytes,", len(vectors.splitlines()), "test cases")
