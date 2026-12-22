"""Score the paired v64e / v65 runs using the previous graders and original receipts.

python -B tools/report_blind.py build
Only reads the redacted QA artifacts. No network or device access.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from runpy import run_path

suite_file = run_path(str(Path(__file__).resolve().parents[1] / "tests/suite_names.py"))[
    "suite_file"
]

if __package__:
    from .report_agent import FILES, MEDIA, SUITES, artifacts, audit, compare, media, require
else:
    from report_agent import FILES, MEDIA, SUITES, artifacts, audit, compare, media, require


DIGESTS = {
    "unseen65": "4d1a39ea32f344b0dabadaf1480256e85586bcb5fe6e39bc908d31aad675652c",
    "holdback64": "12262abacffb09a3eac0a128de7a881f3aff4952d251ed251f249e301f69d415",
    "holdout64": "791c6082c1afab4442eac4a940b94ee76a3a83cabda69149f25363fac417b340",
    "transfer64": "902b93873c19483c9de0751812d9b2384474d508ff284331cfb035c7cc8f6845",
    "novel64": "eccfcb2b13e2ef1b52797d5061d5c75814913c6c292cf833a192fa16f9777f67",
    "blind65": "bd42311b5fd0ad5a759e06dbf0ca9822f15ec96c565134f201b68ba00fe4615a",
}


def breakdown(results):
    """Overlapping slices inferred from frozen task *requirements*, never outcomes."""
    subsets = {}
    for name, group in results.items():
        if name not in DIGESTS:
            continue
        source = Path(__file__).resolve().parents[1] / "tests" / suite_file(name)
        cases = run_path(str(source))["CASES"]
        require(
            hashlib.sha256(repr(cases).encode()).hexdigest() == group["suite"],
            f"suite changed: {name}",
        )
        require(len(cases) == len(group["outcomes"]), "partial slice")
        for case, (before, after) in zip(cases, group["outcomes"]):
            categories = {
                "multi_app": len(case.windows) > 1,
                "conditional": bool(case.branch),
                "clarification": bool(case.question),
                "program": bool(case.program),
                "readback": bool(case.readback),
            }
            for category, applies in categories.items():
                if applies:
                    row = subsets.setdefault(category, dict(n=0, previous=0, candidate=0))
                    row["n"] += 1
                    row["previous"] += int(before == "ok")
                    row["candidate"] += int(after == "ok")
    return subsets


def report(root, candidate="chat65d"):
    require(candidate in {"chat65", "chat65b", "chat65d"}, "invalid release")
    old, new = root / "chat64e", root / candidate
    runs = {s: [old / s / f"{s}-chat64e.jsonl", new / s / f"{s}-{candidate}.jsonl"] for s in SUITES}
    runs["novel64"] = [
        old / "novel64/novel64-candidate.jsonl",
        new / f"novel64/novel64-{candidate}.jsonl",
    ]
    runs["blind65"] = [
        root / "chat65/blind65/blind65-baseline.jsonl",
        new
        / (
            "blind65/blind65-candidate.jsonl"
            if candidate == "chat65"
            else f"blind65/blind65-{candidate}.jsonl"
        ),
    ]
    jobs, sessions, results = set(), set(), {}

    def register(job):
        require(job > 0 and job not in jobs, "duplicate or invalid job")
        jobs.add(job)

    for name, pair in runs.items():
        result = compare(pair)
        require(result["suite"] == DIGESTS[name], f"unexpected suite in {name}")
        require(
            all(not r["missing_ledger"] for r in result["batches"]), f"missing receipts in {name}"
        )
        for path in pair:
            meta, rows, ids, _ = audit(path)
            require(len(rows) == len(result["outcomes"]), f"incomplete batch {path}")
            sid = int(meta["sid"])
            require(sid > 0 and sid not in sessions, "reused or invalid session")
            sessions.add(sid)
            for job in ids:
                register(job)
        results[name] = result

    for key, reader, cases in (("media", media, MEDIA), ("files", artifacts, FILES)):
        samples = []
        for folder in (old, new):
            rows = list(reader(folder, "release"))
            require([r[0] for r in rows] == list(cases), "case mismatch")
            for _, job, _ in rows:
                register(job)
            samples.append(["ok" if passed else "failed" for _, _, passed in rows])
        results[key] = dict(cases=list(cases), outcomes=list(zip(*samples)))

    require(len(jobs) == 110, "expected 55 distinct pairs")
    totals = Counter()
    for key, group in results.items():
        pairs = group["outcomes"]
        counts = Counter((a == "ok", b == "ok") for a, b in pairs)
        group["paired"] = dict(
            both=counts[True, True],
            gained=counts[False, True],
            lost=counts[True, False],
            neither=counts[False, False],
        )
        totals.update(group["paired"])
        group["previous"] = counts[True, True] + counts[True, False]
        group["candidate"] = counts[True, True] + counts[False, True]
    out = dict(
        groups=results,
        paired=totals,
        n=len(jobs) // 2,
        slices=breakdown(results),
        previous=totals["both"] + totals["lost"],
        candidate=totals["both"] + totals["gained"],
    )
    if candidate != "chat65":
        # This separate pair uses chat65 as its baseline. Never pool it
        # with tasks measured on the older chat64e baseline.
        paths = [
            root / "chat65b/unseen65/unseen65-baseline.jsonl",
            new
            / (
                "unseen65/unseen65-candidate.jsonl"
                if candidate == "chat65b"
                else f"unseen65/unseen65-{candidate}.jsonl"
            ),
        ]
        extra = compare(paths)
        require(extra["suite"] == DIGESTS["unseen65"], "unseen suite mismatch")
        for path, row in zip(paths, extra["batches"]):
            meta, _, ids, total = audit(path)
            sid = int(meta["sid"])
            require(
                len(ids) == 6
                and not row["missing_ledger"]
                and total is not None
                and sid > 0
                and sid not in sessions,
                "invalid extra batch",
            )
            sessions.add(sid)
            for job in ids:
                register(job)
        out["additional_65_to_" + candidate.removeprefix("chat")] = extra
        extra["slices"] = breakdown({"unseen65": extra})
    return out


def follow_up(root):
    """Keep later debugging runs separate from the original paired report."""
    stages = ("chat65d", "chat65e", "chat65f", "chat65g")
    reports = {}
    seen = set()
    for name, start, cases, digest in (
        (
            "repair65",
            0,
            ["units", "maps"],
            "4376156a07f2297333e1a02d7f0a8ca114dc715af041fd0985e192b550eee752",
        ),
        (
            "repair_transfer65",
            2,
            ["ends", "books"],
            "a68fcd37e70c236197a9aa85da1cb509da211632ea4e0ab8d254b1be412d6f81",
        ),
    ):
        source = Path(__file__).resolve().parents[1] / "tests" / suite_file(name)
        require(
            hashlib.sha256(source.read_bytes()).hexdigest() == digest, "changed debugging suite"
        )
        runs = reports[name] = {}
        for stage in stages[start:]:
            lines = (root / stage / (name + ".log")).read_text(encoding="utf8").splitlines()
            require(
                len(lines) == 3 and lines[-1] == "restored original session",
                "unfinished debugging batch",
            )
            rows = [json.loads(line) for line in lines[:2]]
            require([r["case"] for r in rows] == cases, "unexpected debugging cases")
            for r in rows:
                jid = r["job"]
                require(
                    jid > 0 and jid not in seen and 0 <= r["posts"] <= 12, "invalid job or budget"
                )
                seen.add(jid)
                if r["outcome"] == "ok":
                    require(
                        r["steps"]
                        == [
                            ["write_file", "done"],
                            ["bash", "nonzero"],
                            ["write_file", "done"],
                            ["bash", "done"],
                        ],
                        "invalid repair sequence",
                    )
            runs[stage] = dict(
                first_measurement=stage == stages[start],
                passed=sum(r["outcome"] == "ok" for r in rows),
                rows=rows,
            )
    pair = [root / k / "unseen65" / f"unseen65-{k}.jsonl" for k in ("chat65d", "chat65g")]
    replay = compare(pair)
    require(replay["suite"] == DIGESTS["unseen65"], "unexpected replay")
    for path, batch in zip(pair, replay["batches"]):
        _, _, ids, total = audit(path)
        require(
            total is not None
            and not batch["missing_ledger"]
            and len(ids) == 6
            and seen.isdisjoint(ids),
            "incomplete or duplicate replay",
        )
        seen.update(ids)
    reports["repeat_six_65d_to_65g"] = replay
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?", type=Path, default=Path("build"))
    parser.add_argument("--candidate", choices=["chat65", "chat65b", "chat65d"], default="chat65d")
    parser.add_argument("--follow-up", action="store_true")
    args = parser.parse_args()
    data = follow_up(args.build) if args.follow_up else report(args.build, args.candidate)
    print(json.dumps(data, ensure_ascii=False, indent=2))
