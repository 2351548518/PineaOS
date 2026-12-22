"""Per-application allowlist binding for the shared model transport."""

import importlib.util
from pathlib import Path

_here = Path(__file__).resolve()
_path = _here.parents[1] / "local_chat/inference_adapter.py"
if _here.parent.name == "app":
    _path = _here.parents[2] / "local_chat/app/inference_adapter.py"
_spec = importlib.util.spec_from_file_location("pinea_inference", _path)
_bridge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bridge)


class ModelAdapter(_bridge.Adapter):
    def __init__(self):
        super().__init__("image_generation")
