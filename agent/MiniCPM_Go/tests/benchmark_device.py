"""Explicit standalone test. No app launch, process signals, log reads or cloud."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from gesture_runner import only, run
from gestures import PRESETS


def main():
    if sys.argv[1:] != ["--mode-and-back"]:
        raise SystemExit("Specify --mode-and-back only for a supervised standalone selector")
    if not only("benchmark"):
        raise SystemExit(
            "Standalone benchmark not active. Use MiniCPM Go's approved preset or the desktop's managed mode tour."
        )
    run("benchmark", PRESETS["mode"][2], lambda s, n: print(s, n, flush=True), wait=1)


if __name__ == "__main__":
    main()
