"""Build the local SVC matrices during installation. Never run in the camera loop."""

import io
import sys

import numpy as np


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


def convert(full, data):
    x, y = data["X"], data["y"]
    if (
        x.shape != (1917, 40)
        or y.shape != (1917,)
        or not np.array_equal(full["classes"], np.arange(14))
    ):
        raise ValueError("Unexpected gesture training set")
    rows = np.vstack((packed(full), packed(simple_model(x, y, full))))
    if rows.shape != (18, 41) or not np.isfinite(rows).all():
        raise ValueError("Invalid classifier coefficients")
    return rows.astype("<f8", copy=False).tobytes()


if __name__ == "__main__":
    # Inputs have already been pinned by the installer. Read those exact
    # bytes over stdin so a file change cannot race the digest checks.
    def read(size):
        with np.load(io.BytesIO(sys.stdin.buffer.read(size)), allow_pickle=False) as arr:
            return dict(arr)

    sys.stdout.buffer.write(convert(read(int(sys.argv[1])), read(-1)))
