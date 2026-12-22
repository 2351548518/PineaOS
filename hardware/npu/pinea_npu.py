"""Validate the Rust vision request against the installed model catalogue."""

from contextlib import contextmanager
from pinea_hal import device, models


@contextmanager
def compute(*other):
    """Own the NPU for the lifetime of a non-camera inference job."""
    leases = device.acquire("npu", *other)
    try:
        yield
    finally:
        device.release(leases)


def params(spec):
    method, name, *args = spec.split()
    if len(args) != 3 or models.MODEL_IDS.get(method) != name:
        raise ValueError("Unsupported vision request")
    thresholds = tuple(map(float, args))
    if not all(0 <= v <= 1 for v in thresholds):
        raise ValueError("Invalid vision thresholds")
    return method, models.model_path(name), thresholds


def load_model(nn, method, path):
    if method not in models.MODEL_IDS or path != models.model_path(models.MODEL_IDS[method]):
        raise ValueError("Unregistered vision model")
    if method == "depth":
        return nn.DepthAnything(model=path, dual_buff=True)
    if method == "hands":
        return nn.HandLandmarks(model=path)
    if method == "ocr":
        return nn.PP_OCR(path)
    if method in ("classify", "obb"):
        return nn.YOLO11(model=path, dual_buff=method == "obb")
    if method in ("pose", "mask"):
        return nn.YOLO11(model=path)
    raise ValueError("Unsupported driver")
