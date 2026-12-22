"""Compare the original paired runs. Do not select the best of repeated runs.

Usage: python tools/report_agent.py [build directory]
Inputs are redacted QA logs. No board, API access or user files required.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

if __package__:
    from .audit_results import audit, compare, require
else:
    from audit_results import audit, compare, require

SUITES = {
    "holdout64": ("chat64", "baseline"),
    "transfer64": ("chat64", "transfer-old"),
    "holdback64": ("chat64c", "holdback-baseline"),
}
MEDIA = ("vision", "colors", "sides", "shapes", "match")
FILES = ("pair", "compute", "conflict", "condition")


def media(folder, label):
    for case in MEDIA:
        path = folder / f"{label}-{case}.log"
        lines = path.read_text(encoding="utf8").splitlines()
        starts = [s for s in lines if s.startswith("start ")]
        require(len(starts) == 1 and starts[0].startswith(f"start {case} job "), str(path))
        require(lines[-2] == "restored previous session", str(path))
        require(lines[-1].startswith(("FAILED ", f"PASS {case} ")), str(path))
        stats = [s for s in lines if s.startswith(case + " ") and " steps " in s]
        require(len(stats) == 1, str(path))
        ok = lines[-1].startswith("PASS ")
        if ok:
            require(stats[0].startswith(case + " done "), str(path))
        yield case, int(starts[0].split()[-1]), ok


def artifacts(folder, label):
    path = folder / f"{label}-files.log"
    lines = path.read_text(encoding="utf8").splitlines()
    require(len(lines) == 5 and lines[-1] == "restored original session", str(path))
    for case, line in zip(FILES, lines):
        match = re.fullmatch(case + r" (\d+) (\w+) posts \d+ tools \[.*\] (PASS|FAIL)", line)
        require(match is not None, str(path))
        ok = match[3] == "PASS"
        if ok:
            require((match[2] == "done") == (case != "conflict"), str(path))
        yield case, int(match[1]), ok


def report(root, candidate="chat64e"):
    out, jobs, sessions = {}, set(), set()

    def register(job):
        require(job > 0 and job not in jobs, "duplicate or invalid job")
        jobs.add(job)

    release = root / candidate
    for name, (folder, batch) in SUITES.items():
        suffix = "release" if candidate == "chat64d" else candidate
        pair = [root / folder / name / f"{batch}.jsonl", release / name / f"{name}-{suffix}.jsonl"]
        result = compare(pair)
        for path in pair:
            meta, rows, ids, _ = audit(path)
            require(len(rows) == len(result["outcomes"]), "missing task in paired runs")
            sid = int(meta["sid"])
            require(sid > 0 and sid not in sessions, "reused or invalid session")
            sessions.add(sid)
            for job in ids:
                register(job)
        out[name] = result
    for key, reader, original in (
        ("media", media, ("chat64", "v63")),
        ("files", artifacts, ("chat64b", "baseline")),
    ):
        samples = []
        for folder, label in (original, (candidate, "release")):
            rows = list(reader(root / folder, label))
            for _, job, _ in rows:
                register(job)
            samples.append(["ok" if passed else "failed" for _, _, passed in rows])
        out[key] = dict(
            cases=list(MEDIA if key == "media" else FILES), outcomes=list(zip(*samples))
        )
    require(len(jobs) == 80, "expected 40 distinct paired tasks")
    for key, rows in out.items():
        counts = Counter((old == "ok", new == "ok") for old, new in rows["outcomes"])
        rows["paired"] = dict(
            both=counts[True, True],
            gained=counts[False, True],
            lost=counts[True, False],
            neither=counts[False, False],
        )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?", type=Path, default=Path("build"))
    parser.add_argument("--candidate", choices=["chat64d", "chat64e"], default="chat64e")
    args = parser.parse_args()
    print(json.dumps(report(args.build, args.candidate), ensure_ascii=False, indent=2))
