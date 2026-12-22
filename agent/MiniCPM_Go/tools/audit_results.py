"""Check immutable suite IDs, paired job accounting and pass counts, offline.

Run from the project root. Input files are the device's redacted JSONL
receipts, never the user's sessions, answers, attachments or an API key.
Missing per-job receipts produce posts=null and cumulative bounds. Timings
cover only measured cases. A partial summary does not imply full coverage.
"""

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path

SUITES = {
    "4d1a39ea32f344b0dabadaf1480256e85586bcb5fe6e39bc908d31aad675652c": 6,
    "bd42311b5fd0ad5a759e06dbf0ca9822f15ec96c565134f201b68ba00fe4615a": 9,
    "eccfcb2b13e2ef1b52797d5061d5c75814913c6c292cf833a192fa16f9777f67": 6,
    "12262abacffb09a3eac0a128de7a881f3aff4952d251ed251f249e301f69d415": 6,
    "791c6082c1afab4442eac4a940b94ee76a3a83cabda69149f25363fac417b340": 15,
    "902b93873c19483c9de0751812d9b2384474d508ff284331cfb035c7cc8f6845": 10,
}
# The suite digest binds the exact ordering of cases. These are one-based
# exceptions to the eight-post cap, independent of the program being scored.
TEN_POST_CASES = {6: {5, 6}, 9: set(range(3, 10)), 10: {5, 6, 8, 10}, 15: {5, 6, 11, 14}}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def _ledgers(path, sid, needed):
    """Accept old sidecars, JSON lists/JSONL and per-job sidecars. No inferred successes."""
    result = {}
    files = [(path.with_suffix(".ledger"), None)]
    files.extend((path.with_suffix(f".{job}.ledger"), job) for job in needed)
    for file, job in files:
        if not file.exists():
            continue
        raw = file.read_text(encoding="utf8")
        try:
            records = json.loads(raw)
        except json.JSONDecodeError:
            records = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if isinstance(records, dict):
            records = [records]
        require(isinstance(records, list) and records, "empty or invalid ledger")
        for record in records:
            require(isinstance(record, dict), "invalid ledger entry")
            j = record.get("job")
            require(
                type(j) is int and j in needed and (job is None or job == j), "unmatched ledger job"
            )
            require(
                str(record.get("sid", sid)) == sid and record.get("batch", path.stem) == path.stem,
                "ledger session/batch mismatch",
            )
            require(j not in result or result[j] == record, "conflicting ledger entries")
            result[j] = record
    return result


def _audit(path):
    with path.with_suffix(".json").open(encoding="utf8") as f:
        meta = json.load(f)
    sid = str(meta.get("sid", ""))
    require(sid.isascii() and sid.isdecimal() and not sid.startswith("0"), "invalid session")
    require(meta.get("suite") in SUITES, "unknown suite")
    n = SUITES[meta["suite"]]
    pairs, jobs, total = {}, set(), 0
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    require(all(isinstance(r, dict) for r in rows), "invalid audit row")
    needed = {r.get("job") for r in rows if "attempted" not in r and "posts" not in r}
    require(all(type(j) is int and j > 0 for j in needed), "missing job ID")
    extras = _ledgers(path, sid, needed)
    unknown, zero = [], []
    pending = 0
    for row in rows:
        if "attempted" in row:
            require(
                all(type(row[k]) is int for k in ("attempted", "posts", "passed", "cap"))
                and row["cap"] > 0
                and "case" not in row
                and "job" not in row,
                "summary fields",
            )
            passed = sum(r["outcome"] == "ok" for r in pairs.values())
            require(
                row["batch"] == path.stem
                and row["attempted"] == len(pairs)
                and row["passed"] == passed
                and row.get("held", n - len(pairs)) == n - len(pairs)
                and row.get("unverified", len(pairs) - passed) == len(pairs) - passed
                and total <= row["posts"] <= total + pending
                and row["posts"] <= row["cap"],
                "summary mismatch",
            )
            total, pending = row["posts"], 0
            continue
        i, j = row["case"], row["job"]
        require(
            type(i) is int and i in range(1, n + 1) and i not in pairs, "duplicate or invalid case"
        )
        require(
            type(j) is int and j > 0 and j not in jobs and row["batch"] == path.stem,
            "job/batch mismatch",
        )
        require(isinstance(row.get("outcome"), str) and row["outcome"], "missing outcome")
        limit = 10 if i in TEN_POST_CASES[n] else 8
        if "posts" not in row:
            require(row["outcome"] != "ok", "invalid stopped case")
            if j in extras:
                extra = extras[j]
                require(
                    extra.get("case", i) == i
                    and row.get("state", extra["state"]) == extra["state"],
                    "stopped case mismatch",
                )
                row.update(state=extra["state"], posts=extra["posts"])
            else:
                # Interrupted without a sidecar. The post count is unknown,
                # not zero. A later cumulative receipt still bounds the gap.
                unknown.append(i)
                pending += limit
                row.setdefault("state", "unknown")
        else:
            require("total" in row, "missing cumulative ledger")
        if "posts" in row:
            require(type(row["posts"]) is int and 0 <= row["posts"] <= limit, "post count")
            total += row["posts"]
            if row["posts"] == 0:
                zero.append(i)
            if j in extras and not pending:
                row.setdefault("total", total)
        if "total" in row:
            require(
                type(row["total"]) is int and total <= row["total"] <= total + pending,
                "non-contiguous ledger",
            )
            total, pending = row["total"], 0
        require(isinstance(row.get("state"), str) and row["state"], "missing job state")
        if row.get("elapsed") is not None:
            duration = row["elapsed"]
            require(
                type(duration) in (int, float) and math.isfinite(duration) and duration >= 0,
                "duration",
            )
        require(
            row["outcome"] != "ok" or (row["state"] == "done" and row["posts"] > 0),
            "unconfirmed completion",
        )
        pairs[i] = row
        jobs.add(j)
    flags = dict(
        final_summary=bool(rows and "attempted" in rows[-1]),
        missing_cases=sorted(set(range(1, n + 1)) - pairs.keys()),
        missing_ledger=unknown,
        zero_posts=zero,
        supplemented=len(extras),
        posts_lower=total,
        posts_upper=total + pending,
    )
    return meta, pairs, jobs, None if unknown else total, flags


def audit(path):
    return _audit(path)[:4]


def classify(row):
    if row is None:
        return "missing"
    if row["outcome"] == "ok":
        return "pass"
    if row["state"] == "done":
        return "done_unverified"
    return "incomplete"


def compare(paths):
    summary, tables, seen = [], [], set()
    sessions = set()
    suite = None
    for path in paths:
        meta, rows, jobs, posts, flags = _audit(path)
        sid = str(meta["sid"])
        require(sid not in sessions, "reused session in paired runs")
        sessions.add(sid)
        require(not (seen & jobs), "reused job in paired runs")
        seen |= jobs
        if suite is None:
            suite = meta["suite"]
        require(meta["suite"] == suite, "different suites")
        n = SUITES[suite]
        counts = Counter(classify(rows.get(i)) for i in range(1, n + 1))
        reasons = Counter(r["outcome"] for r in rows.values() if r["outcome"] != "ok")
        elapsed = [r["elapsed"] for r in rows.values() if r.get("elapsed") is not None]
        successful = [
            r["elapsed"]
            for r in rows.values()
            if r.get("elapsed") is not None and r["outcome"] == "ok"
        ]
        summary.append(
            dict(
                batch=path.stem,
                size=n,
                **counts,
                reasons=reasons,
                posts=posts,
                median_s=round(statistics.median(elapsed), 2) if elapsed else None,
                timed=len(elapsed),
                missing_elapsed=len(rows) - len(elapsed),
                passed_timed=len(successful),
                passed_median_s=round(statistics.median(successful), 2) if successful else None,
                **flags,
            )
        )
        tables.append(rows)
    require(tables, "no batches")
    outcomes = [
        [t[i]["outcome"] if i in t else "missing" for t in tables]
        for i in range(1, SUITES[suite] + 1)
    ]
    return dict(suite=suite, batches=summary, outcomes=outcomes)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("path", type=Path, nargs="+")
    print(json.dumps(compare(p.parse_args().path), ensure_ascii=False, indent=2))
