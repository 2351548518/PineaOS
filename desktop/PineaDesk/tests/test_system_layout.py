"""Keep the desktop test command covering system kernel and recovery suites."""

from pathlib import Path
import unittest

SYSTEM = Path(__file__).resolve().parents[3] / "system"


def load_tests(loader, tests, pattern):
    for area in ("kernel", "init", "recovery"):
        path = SYSTEM / area / "tests"
        if not path.is_dir():
            raise FileNotFoundError(path)
        # Each discovery gets a fresh top-level root.
        tests.addTests(unittest.TestLoader().discover(str(path), pattern or "test*.py"))
    return tests
