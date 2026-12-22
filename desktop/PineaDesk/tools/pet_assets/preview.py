"""Compatibility entry point. The source now lives under assets/pets."""

from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).resolve().parents[4] / "assets/pets/preview.py"), run_name="__main__"
    )
