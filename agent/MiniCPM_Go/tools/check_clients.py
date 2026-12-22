"""Run in an isolated process with the flat staging app path. No device calls."""

import importlib
from pathlib import Path
import sys


def check(base):
    base = base.resolve(strict=True)
    sys.path.insert(0, str(base))
    for name in (
        "pinea_models",
        "pinea_device",
        "ambient_sensor",
        "ambient_voice",
        "ambient_reply",
        "pet_vision",
        "pet_world",
        "pet_peek",
        "pet_local",
        "live",
        "bridge54",
        "attachments57",
        "workspace54",
        "agent_store",
        "protocol",
        "headless54",
    ):
        module = importlib.import_module(name)
        if Path(module.__file__).resolve(strict=True) != base / (name + ".py"):
            raise ImportError(f"Expected a staged module for {name}")
    from pinea_device import acquire, release
    from pinea_models import COMPANION, model_path

    if not callable(acquire) or not callable(release) or not COMPANION:
        raise ImportError("Incomplete PineaOS clients")
    for names in COMPANION.values():
        for key in names:
            if not model_path(key):
                raise ImportError(f"Missing companion model {key}")
    print("Verified flat imports and companion model catalog")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
