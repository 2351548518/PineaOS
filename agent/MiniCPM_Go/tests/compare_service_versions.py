"""Alternate the restored build and the active build on fresh, offline data."""

import json, os, statistics, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
import runtime_limits as qa
import release_service_limits as rel


def compare(name):
    if not __debug__ or os.getuid() != 0:
        raise SystemExit("Use on the paired board")
    os.umask(0o077)
    old = rel.backup(name)
    new = rel.current()
    assert rel.fingerprints(new) == rel.NEW
    pid = rel.test_running(new)
    rows = {"old": [], "new": []}
    with tempfile.TemporaryDirectory(dir="/opt/pineacam", prefix=".compare26-") as folder:
        base = Path(folder)
        for key, pair in [("old", old), ("new", new)]:
            rel.v.atomic(base / key, pair[0], 0o755)
        base.chmod(0o755)
        for i in range(5):
            for which in ("new", "old") if i % 2 else ("old", "new"):
                stats = qa.exercise_binary(
                    base / which, base / (which + "-" + str(i)), which == "new"
                )
                print(i, which, json.dumps(stats, sort_keys=True), flush=True)
                rows[which].append(stats)
    assert rel.test_running(new) == pid
    for title, records in rows.items():
        print(
            "median",
            title,
            json.dumps(
                {
                    k: statistics.median(x[k] for x in records)
                    for k in ["concurrent_home_ms", "reminder_late_ms", "idle_home_ms"]
                },
                sort_keys=True,
            ),
        )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass the paired service26 snapshot name")
    compare(sys.argv[1])
