"""Load the same hardware adapters from a checkout or an installed flat SDK."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

MODULES = {
    "device": "hardware/clients/pinea_device.py",
    "models": "models/pinea_models.py",
    "camera": "hardware/camera/pinea_camera.py",
    "npu": "hardware/npu/pinea_npu.py",
    "sensors": "hardware/sensors/pinea_sensors.py",
}

_folder = Path(__file__).resolve().parent
_checkout = _folder.parts[-3:] == ("frameworks", "PineaSDK", "app")


def __getattr__(name):
    if name not in MODULES:
        raise AttributeError(name)
    relative = Path(MODULES[name])
    path = _folder.parents[2] / relative if _checkout else _folder / relative.name
    spec = spec_from_file_location(relative.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    globals()[name] = module
    return module
