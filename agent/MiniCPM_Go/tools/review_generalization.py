"""Verify logged attempts, release chain and test pins. Offline only."""

import hashlib
import json
from pathlib import Path
import tarfile
import zipfile
from report_generalization import GENERAL, GRADER, APPS, read, report, suite_file, SOURCE_PINS

ROOT = Path(__file__).resolve().parents[1]
A, B, C = (ROOT / "build" / d for d in ("chat66", "chat66b", "chat66c"))
D = ROOT / "build" / "chat66d"
E = ROOT / "build" / "chat66e"
F = ROOT / "build" / "chat66f"
G = ROOT / "build" / "chat66g"
LAST = "b2d6ec23444cabc2e6fd4f8b3c9ac5c9e248e831c8044cd3fc90098ef5875403"
MIXED = "9712de9dc325e594209a99060dae787da5a781ef476201e359917f993715ff0e"
NOVEL = "eb4c06fdedef0d334925b6556b2d8f4b0f1a623e5340b051a386da7d3ef654f2"
HOLD = "3d45a0a0b193eeeace3180a956a311bc90091abbd6a0c6f4ac37a0988b467459"
TRANSFER = "e2651922d9ea0697ca642f6cec20311ee4bbd897d548206035007bf71141fa02"
FRESH = "134ae105bb628d434ef8669940a44f088d0ec0e534077ff898c28747e5dc9091"
MOBILE = "35f80313f4e64ca8d8f5d7f84c876093e4f2d5ff851fdfe1dc6f91ef39f87522"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify_releases(last=G):
    for name, expected in SOURCE_PINS.items():
        assert sha((ROOT / "tests" / suite_file(name)).read_bytes()) == expected
    previous = None
    assert last in (D, G)
    for stage in (A, B, C, D, E, F, G) if last == G else (A, B, C, D):
        backup = stage / "before66.zip"
        assert sha(backup.read_bytes()) == backup.with_suffix(".sha256").read_text().strip()
        with zipfile.ZipFile(backup) as z:
            assert z.testzip() is None
            plan = json.loads(z.read("plan.json"))
            assert len(plan["before"]) == 2
            assert all(sha(z.read(k.lstrip("/"))) == v for k, v in plan["before"].items())
            if previous:
                assert plan["before"] == previous
            previous = plan["after"]
    assert (
        sha((D / "src65.tgz").read_bytes())
        == "ba05da19c2da58279d7e4a53a087aa740a601f43282e46e22abc9123f09d6d34"
    )
    assert (
        sha((E / "src65.tgz").read_bytes())
        == "cef2a16e8f58e8de936e35ffbdcf96a6100489491475740759873f57addea748"
    )
    assert (
        sha((F / "src65.tgz").read_bytes())
        == "c01c99088140a3043fcf97bc6c0a3d8e58c52c6606f1c914792cc68a275ea39a"
    )
    assert (
        sha((G / "src65.tgz").read_bytes())
        == "d072c63986c432a7078bbd2bc12ef9d5cbc27f421014700b23ed786d5d2714e3"
    )
    with tarfile.open(G / "src65.tgz") as archive:
        names = archive.getnames()
        assert len(names) == len(set(names)) == 64
        for name in names:
            assert name.startswith("native/") and ".." not in Path(name).parts
            assert archive.extractfile(name).read() == (ROOT / name).read_bytes()
    return previous


def lines(path):
    return [json.loads(v) for v in path.read_text(encoding="utf-8").splitlines()]


def shell(folder, name, pin, count):
    rows = []
    for i in range(1, count + 1):
        meta = read(folder / f"{i:02}.start")
        record = read(folder / f"{i:02}.json")
        assert (
            meta["suite"] == pin and meta["case"] == record["case"] == i and meta["batch"] == name
        )
        assert 0 <= record["posts"] <= meta["cap"]
        if record["outcome"] == "ok":
            assert record["answer"] and record["evidence"]
        rows.append(record)
    return rows


def apps(folder, suffix):
    group = "transfer66" if suffix.isupper() else "apps66"
    count = 6 if suffix.isupper() else 8
    batch = f"{group}-{suffix}"
    marker = read(folder / group / (batch + ".json"))
    assert marker["suite"] == (MOBILE if suffix.isupper() else APPS)
    key = {"b": "replay-audit", "B": "transfer-audit"}.get(suffix, "audit-" + suffix)
    audit = read(folder / (key + ".json"))
    rows = lines(folder / group / (batch + ".jsonl"))
    summary = rows.pop()
    assert len(rows) == summary["attempted"] == len(audit["cases"]) == count
    assert summary["batch"] == audit["batch"] == batch and summary["held"] == audit["held"] == 0
    assert summary["passed"] == audit["passed"] == sum(r["outcome"] == "ok" for r in rows)
    assert sum(r["posts"] for r in rows) == summary["posts"] == audit["posts"]
    for i, (r, check) in enumerate(zip(rows, audit["cases"]), 1):
        assert r["case"] == i and r["batch"] == batch and 0 <= r["posts"] <= 10
        assert all(
            check[k] == r[k] for k in ("case", "posts", "outcome", "state", "windows", "tools")
        )
        if r["outcome"] == "ok":
            assert check["executed"] and len(check["apps"]) == r["windows"] and r["state"] == "done"
        r["apps"] = check["apps"]
    return rows


def earlier(folder):
    results = []
    for k in ("repair65", "repair_transfer65"):
        entries = (folder / (k + ".log")).read_text(encoding="utf8").splitlines()
        assert len(entries) == 3 and entries[-1] == "restored original session"
        results.extend(json.loads(r) for r in entries[:2])
    rows = lines(folder / "unseen65" / ("unseen65-" + folder.name + ".jsonl"))
    assert rows[-1]["attempted"] == 6 and rows[-1]["held"] == 0 and len(rows) == 7
    return results + rows[:-1]


def collect(last=G):
    versions = verify_releases(last)
    first = report(A)
    seen = {j for p in first["pairs"] for j in p["jobs"]}
    groups = {}

    def add(label, rows):
        for row in rows:
            assert row["job"] > 0 and row["job"] not in seen
            seen.add(row["job"])
        groups[label] = dict(
            passed=sum(r["outcome"] == "ok" for r in rows),
            n=len(rows),
            posts=sum(r["posts"] for r in rows),
            jobs=[r["job"] for r in rows],
            outcomes=[r["outcome"] for r in rows],
            verified_apps=sorted(
                {a for r in rows if r["outcome"] == "ok" for a in r.get("apps", ())}
            ),
        )

    for folder, tag in [(B, "b"), (C, "c")]:
        add("known-shell-" + tag, shell(folder / "generalize66" / tag, tag, GENERAL, 11))
        add("known-apps-" + tag, apps(folder, tag))
    for folder, tag in [(A, "A"), (B, "B"), (C, "C")]:
        control = "check66c" if tag == "C" else "transfer_shell66"
        add(
            "transfer-shell-" + tag,
            shell(folder / control / tag, "transfer-shell-" + tag, TRANSFER, 6),
        )
        add("transfer-apps-" + tag, apps(folder, "D" if tag == "C" else tag))
    add("fresh-shell", shell(C / "check66c" / "general", "check66c-general", FRESH, 6))
    add("previous-regression", earlier(C))
    assert len(seen) == 128

    def combine(stage, suite, tag, pin):
        prefix = stage / suite / (suite + "-" + tag)
        mixed = lines(prefix.with_suffix(".jsonl"))
        total = mixed.pop()
        assert read(prefix.with_suffix(".json"))["suite"] == pin
        assert (
            [r["case"] for r in mixed] == [1, 2, 3]
            and total["held"] == 0
            and total["attempted"] == 3
        )
        for row in mixed:
            if "posts" not in row:
                assert row["outcome"] != "ok"
                (proof,) = [
                    x for x in audited if x["job"] == row["job"] and x["outcome"] == row["outcome"]
                ]
                row["posts"] = proof["posts"]
        assert all(
            r["batch"] == prefix.name
            and (r["outcome"] != "ok" or (r["windows"] == 2 and r["state"] == "done"))
            for r in mixed
        )
        assert sum(r["posts"] for r in mixed) == total["posts"] <= total["cap"]
        assert total["passed"] == sum(r["outcome"] == "ok" for r in mixed)
        return mixed

    if last == G:
        audited = read(G / "mixed-audit.json")
        assert len(audited) == len(set(x["job"] for x in audited)) == 30
        assert audited[:18] == read(F / "mixed-audit.json")
        for root, group, label in (
            (D, "mixed66", "A"),
            (E, "mixed66", "B"),
            (E, "novel66e", "A"),
            (F, "mixed66", "fA"),
            (F, "novel66e", "B"),
            (F, "hold66f", "A"),
            (G, "mixed66", "gA"),
            (G, "novel66e", "gA"),
            (G, "hold66f", "B"),
            (G, "last66g", "A"),
        ):
            batch = group + "-" + label
            log = lines(root / group / (batch + ".jsonl"))[:-1]
            checks = [x for x in audited if x["batch"] == batch]
            for row, verified in zip(log, checks, strict=True):
                assert all(row[key] == verified[key] for key in ("case", "job", "outcome"))
                if row["outcome"] == "ok":
                    assert len(verified["apps"]) == len(verified["titles"]) == 2
                    assert type(verified["stdout"]) == int
    detail = {}

    def split(name, rows):
        assert rows
        detail[name] = {
            "n": len(rows),
            "passed": sum(r["outcome"] == "ok" for r in rows),
            "failures": [
                dict(job=r["job"], reason=r["outcome"]) for r in rows if r["outcome"] != "ok"
            ],
        }

    for stage in (D, G) if last == G else (D,):
        group = "final-" if stage == last else "candidate-d-"
        name = "verify66" + stage.name[-1]
        audit = read(stage / "shell-audit.json")
        commands = []
        assert len(audit) == len(set(r["job"] for r in audit)) == 23
        for tag, folder, pin, n in [
            (1, "generalize66", GENERAL, 11),
            (2, "transfer_shell66", TRANSFER, 6),
            (3, "check66c_general", FRESH, 6),
        ]:
            batch = f"{name}-{tag}"
            saved = shell(stage / name / folder, batch, pin, n)
            commands.extend(saved)
            for row, checked in zip(saved, [x for x in audit if x["batch"] == batch], strict=True):
                assert all(
                    row[k] == checked[k] for k in ("case", "job", "steps", "posts", "outcome")
                )
            add(group + folder, saved)
        add(group + "apps-main", apps(stage, "e" if stage == D else "g"))
        add(group + "apps-transfer", apps(stage, "F" if stage == D else "H"))
        add(group + "mixed", combine(stage, "mixed66", "A" if stage == D else "gA", MIXED))
        old = earlier(stage)
        add(group + "previous", old)
        if stage == last:
            assert sum(r["category"] in ("language", "script", "repair") for r in commands) == 23
            for cat in ("language", "script", "repair"):
                split(cat, [r for r in commands if r["category"] == cat])
            split("python-repair", old[:4])
            split("prior-multi-step", old[4:])
        if stage == G:
            assert (
                sha((ROOT / "tests/mixed.py").read_bytes())
                == "a568b5af103db738395a80d4668a47d628e26f0aaa89ee6a4affc9e9bb589212"
            )
            assert (
                sha((ROOT / "tests/novel_terminal.py").read_bytes())
                == "29d8386f32a4bf1d931dc019dd61328a93619c5ce2d26921d682d36764111041"
            )
            assert (
                sha((ROOT / "tests/holdout_conditional.py").read_bytes())
                == "e8db65ef21af1f88b9dc09834bf2e9e230ecf3d01ddcd306f187b3a15881171b"
            )
            add("candidate-e-mixed", combine(E, "mixed66", "B", MIXED))
            add("candidate-e-novel", combine(E, "novel66e", "A", NOVEL))
            assert (
                sha((ROOT / "tests/holdout_programs.py").read_bytes())
                == "e251af0635abb230c46fce3554da71446cd4a339f442fe6b47bd3776ae529889"
            )
            add("candidate-f-mixed", combine(F, "mixed66", "fA", MIXED))
            add("candidate-f-novel", combine(F, "novel66e", "B", NOVEL))
            add("candidate-f-hold", combine(F, "hold66f", "A", HOLD))
            add(group + "novel", combine(G, "novel66e", "gA", NOVEL))
            add(group + "hold", combine(G, "hold66f", "B", HOLD))
            add(group + "unseen", combine(G, "last66g", "A", LAST))
        assert len(seen) == (178 if stage == D else 252)
    final = [g for k, g in groups.items() if k.startswith("final-")]
    summary = {k: sum(r[k] for r in final) for k in ("n", "passed", "posts")}
    summary["no_tools"] = sum(r.get("no_tools", False) for r in audit)
    summary["apps"] = sorted(set().union(*(r["verified_apps"] for r in final)))
    summary["attempted_posts"] = sum(g["posts"] for g in groups.values()) + sum(
        first["summary"]["total"][k] for k in ("posts_old", "posts_new")
    )
    summary["diagnostic_spelling"] = [r["job"] for r in audit if r.get("diagnostic_spelling")]
    if last == G:
        # Count observed transitions within tasks only. Never connect the
        # final app of one job to the initial app of the next.
        routes = [
            x["apps"]
            for x in audited
            if x["outcome"] == "ok"
            and x["batch"] in {"mixed66-gA", "novel66e-gA", "hold66f-B", "last66g-A"}
        ]
        for key in ("g", "H"):
            routes.extend(x["apps"] for x in apps(G, key) if x["outcome"] == "ok")
        summary["app_checks"] = {
            "passed": len(routes),
            "visits": sum(map(len, routes)),
            "transitions": sorted({p for row in routes for p in zip(row, row[1:])}),
        }
        summary["apps"] = sorted({a for row in routes for a in row})
    return dict(
        installed=versions,
        distinct_jobs=len(seen),
        first_attempts=first["summary"],
        batches=groups,
        final=summary,
        final_breakdown=detail,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("do not use -O")
    print(json.dumps(collect(), ensure_ascii=False, indent=2))
