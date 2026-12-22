"""Aggregate full paired batches only, without exporting user or model text."""

from pathlib import Path
import hashlib
import json
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import holdout_environment as suite

PIN = "074cecf8bd14f8e20c7477f6e2f3769cf08892b9f3b9526e3531eb4379a60805"


def check(ok):
    if not ok:
        raise ValueError("unpaired or inconsistent audit")


def batch(path):
    rows = [json.loads(line) for line in Path(path).read_text("utf8").splitlines()]
    stats = rows.pop()
    n = len(suite.CASES)
    check(len(rows) == n == stats["attempted"] and stats["held"] == 0)
    check(len({r["job"] for r in rows}) == n)
    for i, (r, case) in enumerate(zip(rows, suite.CASES), 1):
        check(r["case"] == i == r["original_case"] and r["batch"] == stats["batch"])
        check(
            r["suite"] == "holdout70"
            and r["prompt_sha256"] == hashlib.sha256(case.prompt.encode()).hexdigest()
        )
        check(
            r["elapsed"] >= 0 and r["posts"] >= 0 and (r["outcome"] != "ok" or r["state"] == "done")
        )
    passed = [r["outcome"] == "ok" for r in rows]
    check(sum(passed) == stats["passed"] and stats["posts"] == sum(r["posts"] for r in rows))
    return (
        rows,
        passed,
        dict(
            passed=sum(passed),
            device=sum(passed[7:]),
            knowledge=sum(passed[:7]),
            median_seconds=round(statistics.median(r["elapsed"] for r in rows), 2),
            total_seconds=round(sum(r["elapsed"] for r in rows), 2),
            posts=stats["posts"],
            done_without_pass=sum(r["state"] == "done" for r in rows) - sum(passed),
            failed_cases=[i for i in range(1, n + 1) if not passed[i - 1]],
        ),
    )


def paired(first, second):
    check(hashlib.sha256((HERE / "holdout_environment.py").read_bytes()).hexdigest() == PIN)
    left, a, before = batch(first)
    right, b, after = batch(second)
    check(
        left[0]["batch"] != right[0]["batch"]
        and not ({r["job"] for r in left} & {r["job"] for r in right})
    )
    return dict(
        old=before,
        new=after,
        improved=[i for i, (x, y) in enumerate(zip(a, b), 1) if y and not x],
        regressed=[i for i, (x, y) in enumerate(zip(a, b), 1) if x and not y],
    )


if __name__ == "__main__":
    print(json.dumps(paired(*sys.argv[1:]), sort_keys=True))
