"""Rebuild the shared three-character animation file from both project trees."""

from pathlib import Path
import sys

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / "desktop/PineaDesk" / "tools" / "pet_assets")
)
from bake import build

if __name__ == "__main__":
    build()
