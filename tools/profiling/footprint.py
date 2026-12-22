"""Measure actual cross-compiled service file sizes, excluding test binaries."""

import argparse
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "services/target/aarch64-unknown-linux-gnu/release"
check = runpy.run_path(str(ROOT / "tools/deploy/stage.py"))["check_arm64"]


def measure(folder):
    sizes = {}
    for name in ("pinea-camera", "pinea-audio", "pinea-power"):
        data = (folder / name).read_bytes()
        check(data, name)
        sizes[name] = len(data)
    return sizes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=DEFAULT)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.bin == DEFAULT and not DEFAULT.is_dir():
        parser.error("Build ARM64 services first with tools/pinea.py devices")
    sizes = measure(args.bin)
    previous = measure(args.baseline) if args.baseline else {}
    for name, size in sizes.items():
        delta = f" ({size - previous[name]:+d})" if name in previous else ""
        print(f"{name:<16} {size:8d} bytes{delta}")
    print("Total", sum(sizes.values()), "bytes on disk")
