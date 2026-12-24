"""On-device post-install test. Leave all frames in RAM and never acquire the camera."""

import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

SDK = Path("/opt/pineacam/apps16")
sys.path[:0] = [str(SDK / "sdk"), str(SDK / "gesture_classifier")]
import pinea_runtime as rt
from prepare_model import simple_model


class Local:
    def request(self, key, value):
        if key == "model" and value.startswith("hands "):
            return "vision", "ready"
        assert key == "freeze"

    def media(self, *_):
        return None

    def close(self):
        pass


class Trace(rt.Application):
    def _paint(self, kind, ptr, n, width, height, dest):
        if kind == 0:
            self.labels_seen.add(rt.C.string_at(ptr, n).decode())
        return super()._paint(kind, ptr, n, width, height, dest)

    def classify(self, coords, hand, label, confidence):
        points = [0] * 8 + [160, 112, 20]
        for x, y in coords.reshape(-1, 2):
            points.extend((160 + x * (1 - 2 * hand), 112 + y, -5))
        line = (
            f"frame\n320 224 15\n0 0 20 20 993 {hand} 0|" + " ".join(map(str, points)) + "|unused"
        )
        self.event(5, data=line.encode())
        self.labels_seen = set()
        self.frame()
        assert not self.errors
        assert any(f"#{label} {confidence:.0%}" in s for s in self.labels_seen), (hand, label)


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions for device tests")
    root = Path("/maixapp/apps/gesture_classifier")
    with np.load(root / "trainSets.npz", allow_pickle=False) as data:
        x, y = data["X"], data["y"]
    with np.load(root / "clf_dump.npz", allow_pickle=False) as full:
        models = (dict(full), simple_model(x, y, full))
    scale = np.tile([320, 224], 20)
    coords = np.rint(x * scale).astype(int)
    count = 0
    with Trace("gesture_classifier", adapter=Local()) as page:
        page._benchmark_labels = set()
        page.event()
        page.event(5, data=b"frame\n320 224 15")
        for model in models:
            n = len(model["_W"])
            if n == 4:
                page.event(1, 301, 42)
                page.event(1, 120, 412)
            scores = ((coords / scale - model["scaler_mean"]) / model["scaler_std"]) @ model[
                "_W"
            ].T + model["_B"]
            conf = 1 / np.exp(scores - scores.max(axis=1, keepdims=True)).sum(axis=1)
            for label in range(n):
                ids = np.where((scores.argmax(axis=1) == label) & (y == label))[0]
                i = ids[np.argmin(abs(conf[ids] - 0.85))]
                for hand in (0, 1):
                    page.classify(coords[i], hand, label, conf[i])
                    count += 1
    assert count == 36
    print("Device Rust gesture labels and displayed confidence passed:", count)


if __name__ == "__main__":
    main()
