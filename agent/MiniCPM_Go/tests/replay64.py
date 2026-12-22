"""Reuse the original grading and execution function in a fresh set of sessions."""
import argparse
import hashlib
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
SUITES={
    "unseen65": ("37305d4f03238f4b9f25950faf082798ee785c5cc5336f214fdf72c39e7048d0",52),
    "blind65": ("eefbd9e5f2866402b3f4de20814e4e5ae5b5a100bf9b85edbbb65ea8ce2c4c5c",86),
    "novel64": ("bb2e85ef26825d291495dbecd52fef30c93100feba9d5a3c176ad9efb43debce",52),
    "holdout64": ("c574e3ae821846c4c46ca3b5dc1a728a8f67937d6f3c9e020df51731c339fa77",140),
    "transfer64": ("c14a12b7cc629d17688b222ee98e6bf15f5aba05381f4bc2efbf24d648384db7",100),
    "holdback64": ("a105c53d4ccbe3c3b1098baff49f435130ee3788cb4d7ca09ec6069b143d1444",52),
}


def run(name):
    import fcntl
    if not __debug__ or not sys.flags.isolated or os.getuid()!=0:
        raise SystemExit(2)
    os.umask(0o077)
    for module,(digest,_) in SUITES.items():
        assert hashlib.sha256((HERE/(module+".py")).read_bytes()).hexdigest()==digest
    sys.path.insert(0,str(HERE))
    suite=__import__(name)
    driver=suite.d if name in ("novel64","blind65","unseen65") else getattr(suite,"driver",suite)
    driver.CASES=suite.CASES
    # Pace independent tasks only. Do not change scoring, deadlines, model
    # budgets or retries within any attempt. run_case rechecks user activity.
    attempt = driver.run_case
    next_case = 0.0
    def paced(*values):
        nonlocal next_case
        time.sleep(max(0, next_case-time.monotonic()))
        started = time.monotonic()
        result = attempt(*values)
        next_case = started + 2.4 * values[-1].get("posts",0)
        return result
    driver.run_case = paced
    # Sessions live in a shared service. Different build directories must
    # never attach to a previous build's measurements or idempotency keys.
    stage=HERE.parent.name
    assert stage.isascii() and stage.isalnum() and len(stage)<=18
    args=SimpleNamespace(batch=name+"-"+stage,count=len(suite.CASES),max_posts=SUITES[name][1])
    folder=HERE.parent/name
    folder.mkdir(mode=0o700,exist_ok=True)
    assert not folder.is_symlink() and folder.stat().st_uid==0 and folder.stat().st_mode&0o077==0
    import device63
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            return driver.batch_run(device63,args,folder)
        except driver.Invalid as e:
            print("STOP",str(e),flush=True)
            return 2


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--paid",required=True,choices=SUITES)
    sys.exit(run(parser.parse_args().paid))
