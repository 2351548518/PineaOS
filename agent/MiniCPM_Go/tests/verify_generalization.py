"""Single independent run of three frozen suites, paced between jobs only.

python -IBu tests/verify_generalization.py --self-test
python3 -IBu tests/verify_generalization.py --paid
"""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
CHECK = "390a5dc7ed5887ec2af8f381ce29bd3cd796bc935fff49a7054911142eb04bce"
if hashlib.sha256((HERE / "check_followup.py").read_bytes()).hexdigest() != CHECK:
    raise RuntimeError("changed suite")
sys.path.insert(0, str(HERE))
import check_followup

# check66c verifies transfer_shell66, which verifies generalize66 and holdout64.
SUITES = (
    ("generalize66", check_followup.transfer.load_driver(), "verify66d-1"),
    ("transfer_shell66", check_followup.transfer.g, "verify66d-2"),
    ("check66c_general", check_followup.fresh, "verify66d-3"),
)
ROOT = HERE.parent / "verify66d"
STEP_NS = 2_450_000_000
check = check_followup.check


def pause(started, posts, clock=time):
    deadline = started + posts * STEP_NS
    while True:
        remaining = deadline - clock.monotonic_ns()
        if remaining <= 0:
            return
        clock.sleep(remaining / 1_000_000_000)


def resume_delay(marker, row, cap, clock=time):
    # Across processes use the previous start marker. Unknown posts on an
    # interrupted attempt cost its full cap for pacing, never for scoring.
    age = max(0, clock.time_ns() - marker.stat().st_mtime_ns)
    pause(clock.monotonic_ns() - age, row.get("posts", cap), clock)


@contextmanager
def paced(driver, last_result, clock=time):
    """Observe the driver's two durable writes. Do not change cases, jobs or rows."""
    save = driver.save
    started = None
    cap = None

    def checkpoint(path, data):
        nonlocal started, cap
        save(path, data)
        if path.suffix == ".start":
            started = clock.monotonic_ns()
            cap = data["cap"]
        elif path.suffix == ".json" and path != last_result and sys.exc_info()[0] is None:
            # run_one has already restored the session and the result is safe.
            # The driver's normal idle guard runs again after this pause.
            pause(started, data.get("posts", cap), clock)

    driver.save = checkpoint
    try:
        yield
    finally:
        driver.save = save


def plan(root):
    previous = last = None
    for name, driver, batch in SUITES:
        folder = root / name
        seen = {r["case"]: r for r in driver.results(folder, batch)}
        for i, case in enumerate(driver.CASES, 1):
            if i in seen:
                check(last is None, "out-of-order-checkpoint")
                previous = (folder / f"{i:02}.start", seen[i], case.limit)
            else:
                last = folder / f"{i:02}.json"
    return previous, last


def run(root):
    previous, last = plan(root)
    if last and previous:
        resume_delay(*previous)
    total = passed = posts = 0
    for name, driver, batch in SUITES:
        folder = root / name
        print(
            json.dumps(dict(suite=name, sha256=driver.SUITE, batch=batch, cap=driver.CAP)),
            flush=True,
        )
        if last:
            with paced(driver, last):
                driver.paid(folder, batch)
        rows = driver.results(folder, batch)
        check(len(rows) == len(driver.CASES), "incomplete-suite")
        ok = sum(r["outcome"] == "ok" for r in rows)
        used = sum(r.get("posts", 0) for r in rows)
        print(
            json.dumps(
                dict(
                    suite=name,
                    passed=ok,
                    attempted=len(rows),
                    posts_known=used,
                    outcomes=[r["outcome"] for r in rows],
                )
            ),
            flush=True,
        )
        total += len(rows)
        passed += ok
        posts += used
    print(
        json.dumps(
            dict(
                attempted=total,
                passed=passed,
                posts_known=posts,
                cap=sum(d.CAP for _, d, _ in SUITES),
            )
        ),
        flush=True,
    )
    return int(passed != total)


def self_test():
    from types import SimpleNamespace

    SUITES[0][1].self_test()
    check_followup.self_test()
    check(
        [len(d.CASES) for _, d, _ in SUITES] == [11, 6, 6]
        and [d.SUITE for _, d, _ in SUITES]
        == [check_followup.transfer.DRIVER, check_followup.PREVIOUS, CHECK],
        "suite-mismatch",
    )
    keys = {
        d.h.request_key("generalize66-" + batch, i)
        for _, d, batch in SUITES
        for i in range(1, len(d.CASES) + 1)
    }
    check(len(keys) == 23, "batch-keys")

    class Clock:
        now = 0

        def monotonic_ns(self):
            return self.now

        time_ns = monotonic_ns

        def sleep(self, duration):
            self.now += round(duration * 1_000_000_000)

    clock = Clock()
    saved = []
    stub = SimpleNamespace(save=lambda path, row: saved.append((path, dict(row))))
    original = stub.save
    last_path = Path("last/06.json")
    for n, (elapsed, posts) in enumerate(((0, 1), (4, 3), (14, 2), (1, 0), (5, 7)), 1):
        started = clock.now
        result = dict(posts=posts, outcome="answer")
        with paced(stub, last_path, clock):
            stub.save(Path(f"{n:02}.start"), dict(cap=7))
            clock.sleep(elapsed)
            check(clock.now == started + elapsed * 10**9, "in-job-sleep")
            stub.save(Path(f"{n:02}.json"), result)
        check(clock.now == started + max(elapsed * 10**9, posts * STEP_NS), "pace")
        check(stub.save is original and saved[-1][1] == result, "changed-result")
    started = clock.now
    with paced(stub, last_path, clock):
        stub.save(last_path.with_suffix(".start"), dict(cap=7))
        stub.save(last_path, dict(posts=7))
    check(clock.now == started, "final-sleep")
    marker = SimpleNamespace(stat=lambda: SimpleNamespace(st_mtime_ns=started))
    clock.sleep(2)
    resume_delay(marker, dict(posts=3), 7, clock)
    check(clock.now == started + 3 * STEP_NS, "resume")
    resume_delay(marker, dict(outcome="interrupted"), 7, clock)
    check(clock.now == started + 7 * STEP_NS, "interrupted")
    print("PASS verify66d 23 frozen cases, resume, pacing, unchanged records")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    args = cli.parse_args()
    if HERE.parent.name in ("chat66e", "chat66f", "chat66g"):
        global ROOT, SUITES
        version = HERE.parent.name[-3:]
        ROOT = HERE.parent / ("verify" + version)
        SUITES = tuple(
            (folder, driver, batch.replace("66d-", version + "-"))
            for folder, driver, batch in SUITES
        )
    if args.self_test:
        self_test()
        return 0
    check(
        sys.platform == "linux" and sys.flags.isolated and __debug__ and os.getuid() == 0,
        "board-only",
    )
    import fcntl

    os.umask(0o077)
    for folder in [ROOT] + [ROOT / name for name, _, _ in SUITES]:
        folder.mkdir(mode=0o700, exist_ok=True)
        check(
            not folder.is_symlink()
            and folder.stat().st_uid == 0
            and folder.stat().st_mode & 0o077 == 0,
            "private-folder",
        )
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return run(ROOT)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(
            "STOP",
            str(exc) if isinstance(exc, check_followup.fresh.h.Invalid) else type(exc).__name__,
            flush=True,
        )
        sys.exit(2)
