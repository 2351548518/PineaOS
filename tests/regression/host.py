"""Full SDK, desktop and loopback suite with host dependencies."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


SDK = ROOT / "frameworks/PineaSDK"


def host():
    run(sys.executable, "-IB", "-X", "utf8", SDK / "tools/check_apps.py")
    run(
        sys.executable,
        "-B",
        "-X",
        "utf8",
        "-m",
        "unittest",
        "discover",
        "-s",
        "desktop/PineaDesk/tests",
    )
    run(sys.executable, "-B", "-X", "utf8", "services/PineaNetwork/tests/retry_loopback.py")

    run(sys.executable, "-IB", "-X", "utf8", SDK / "tests/test_hal.py")


if __name__ == "__main__":
    host()
