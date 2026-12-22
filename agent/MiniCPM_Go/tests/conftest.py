"""Keep normal pytest compatible with the grouped development tree."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "app/runtime").is_dir():
    sys.path.insert(0, str(ROOT))
    from tools.layout import activate

    activate(ROOT)
    # Retain v53-only regression fixtures outside the shipping app.
    sys.path.insert(0, str(ROOT / "tests/fixtures/legacy_ui"))
