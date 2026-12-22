"""Public agent fixtures, import boundaries and independent evaluators."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


GO = ROOT / "agent/MiniCPM_Go"


def test():
    run(sys.executable, '-IB', '-X', 'utf8', GO / 'tests/fresh_acceptance.py')
    for name in ("holdout_environment", "transfer_board", "recheck_apps", "board_acceptance"):
        run(sys.executable, "-IB", "-X", "utf8", GO / "tests" / (name + ".py"), "--self-test")
    run(sys.executable, "-IB", "-X", "utf8", GO / "tests/test_agent_modules.py")


if __name__ == "__main__":
    test()
