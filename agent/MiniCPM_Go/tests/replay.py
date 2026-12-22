"""Reuse the original grading and execution function in a fresh set of sessions."""

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES, suite_file

SUITES = {
    "unseen65": ("c4496ca109b08ffd15153e154f3ed37a38301632766476d173d996f3832c9075", 52),
    "blind65": ("38f90139f83b2497f62ab607577995fef7eef645a1e4c97c991ab698b1403d41", 86),
    "novel64": ("f7e8567af6d120d963b1b7b25430111beb172bd0ac28c042c810b72c72fd9827", 52),
    "holdout64": ("7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8", 140),
    "transfer64": ("b839db60130adcb1d81ccaf40cd335f32d133b2da5f1e8c21d39cd16dc1fe830", 100),
    "holdback64": ("ab67696b999a2f16c35b905d043e0ad917dbc045eccf5e974dbbb7cfc2788109", 52),
}


def run(name):
    import fcntl

    if not __debug__ or not sys.flags.isolated or os.getuid() != 0:
        raise SystemExit(2)
    os.umask(0o077)
    for module, (digest, _) in SUITES.items():
        assert hashlib.sha256((HERE / suite_file(module)).read_bytes()).hexdigest() == digest
    suite = __import__(MODULES[name])
    driver = (
        suite.d if name in ("novel64", "blind65", "unseen65") else getattr(suite, "driver", suite)
    )
    driver.CASES = suite.CASES
    # Pace independent tasks only. Do not change scoring, deadlines, model
    # budgets or retries within any attempt. run_case rechecks user activity.
    attempt = driver.run_case
    next_case = 0.0

    def paced(*values):
        nonlocal next_case
        time.sleep(max(0, next_case - time.monotonic()))
        started = time.monotonic()
        result = attempt(*values)
        next_case = started + 2.4 * values[-1].get("posts", 0)
        return result

    driver.run_case = paced
    # Sessions live in a shared service. Different build directories must
    # never attach to a previous build's measurements or idempotency keys.
    stage = HERE.parent.name
    assert stage.isascii() and stage.isalnum() and len(stage) <= 18
    args = SimpleNamespace(
        batch=name + "-" + stage, count=len(suite.CASES), max_posts=SUITES[name][1]
    )
    folder = HERE.parent / name
    folder.mkdir(mode=0o700, exist_ok=True)
    assert (
        not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0
    )
    import device_acceptance

    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            return driver.batch_run(device_acceptance, args, folder)
        except driver.Invalid as e:
            print("STOP", str(e), flush=True)
            return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--paid", required=True, choices=SUITES)
    sys.exit(run(parser.parse_args().paid))
