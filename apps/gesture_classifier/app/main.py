"""PineaSDK application entry for MaixCAM2, including standalone launches."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, "/opt/pineacam/apps16/sdk")
    from pinea_runtime import run_direct
    run_direct(Path(__file__).resolve().parent.name)
