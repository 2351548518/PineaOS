"""Re-grade synthetic sessions from the pinned board run, without resending tasks.
Outputs public receipts, counts and categories. No raw screen or personal data.
"""

import collections
import hashlib
import importlib
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES
import orders
import app_trials

d = app_trials.d


def observed(trace):
    rows = []
    # Local-only suffixes (e.g. a settings reading) are outside the JSON.
    # Discard them without dropping the public click that produced the receipt.
    for op, label, v in re.findall(
        r"(?m)^(open_app|tap_control|screen_back|read_screen) → ([^{}\n]*)(\{[^\n]+\})(?: 屏幕亮度 [^\n]*)?$",
        trace,
    ):
        page = json.loads(v)
        fields = {
            f: page[f]
            for f in (
                "app",
                "title",
                "rev",
                "selected",
                "paused",
                "resolution",
                "axes",
                "speed",
                "mode",
                "sort",
                "position",
            )
            if f in page
        }
        if op == "tap_control":
            fields["action"] = label.partition(" · ")[2].strip()
        rows.append(dict(op=op, **fields))
    return rows


def read(db, jid, label):
    row = db.execute(
        """SELECT j.sid,j.state,j.output,t.trace,j.text,b.used,t.request_id,t.photo,s.name
      FROM jobs j JOIN sessions s ON j.sid=s.id JOIN agent_turns t ON j.id=t.job AND j.sid=t.sid
      JOIN turn_post_budget b ON j.id=b.job WHERE j.id=? AND s.name LIKE ?""",
        (jid, label),
    ).fetchone()
    assert row and not row[7] and row[1] not in ("queued", "running")
    sid, state, answer, trace, text, posts, req, _, actual = row
    trace = trace or ""
    steps = d.steps(db, sid, jid)
    receipts = observed(trace)
    assert not {"take_photo", "set_brightness", "see_screen", "open_photo", "go_pet"} & {
        k for k, _ in steps
    }
    item = dict(
        job=jid,
        state=state,
        posts=posts,
        steps=steps,
        receipts=receipts,
        digest=hashlib.sha256(trace.encode()).hexdigest(),
        handoff="已回到对话" in trace.splitlines(),
        http=collections.Counter(re.findall(r"(?m)^MAP .*?\bhttp=(\d+)", trace)),
    )
    return row, item


def collect(db):
    results = []
    for f in sorted(ROOT.glob("*67/*67-*.jsonl")):
        module = f.parent.name
        assert module in (
            "selectors67",
            "business67",
            "preview67",
            "depth67",
            "files67",
            "follow67",
            "album67",
            "pairs67",
            "reverse67",
            "selected67",
        )
        suite = importlib.import_module(MODULES[module])
        for line in f.read_text().splitlines():
            orig = json.loads(line)
            if "job" not in orig:
                continue
            idx = orig.get("original_case", orig["case"])
            batch = orig["batch"]
            case = suite.CASES[idx - 1]
            row, x = read(db, orig["job"], "独立验收 64 " + batch)
            sid, state, answer, trace, text, posts, key, _, label = row
            assert (
                label == "独立验收 64 " + batch
                and batch == f.stem
                and text == "agent-goal " + case.prompt
            )
            # A separately logged reply can append to a paused job. Use the
            # immutable pre-reply receipt set when scoring the initial trial.
            if orig.get("state") == "paused" and (ROOT / "recovery67.json").exists():
                recovery = json.loads((ROOT / "recovery67.json").read_text())
                if recovery["job"] == orig["job"]:
                    prior = json.loads((ROOT / "audit67-ABCDE.json").read_text())["records"]
                    (before,) = [v for v in prior if v["job"] == orig["job"]]
                    assert before["digest"] == recovery["initial_digest"] == orig["digest"]
                    assert before["outcome"] == orig["outcome"] and before["state"] == "paused"
                    assert key == d.request_key(batch, orig["case"]) and before["case"] == idx
                    assert recovery["same_task_reply"] and recovery["digest"] == x["digest"]
                    assert recovery["posts"] == posts and before["posts"] == orig["posts"] <= posts
                    results.append(before)
                    continue
            assert key == d.request_key(batch, orig["case"]) and posts == orig.get("posts", posts)
            assert x["digest"] == orig.get("digest", x["digest"])
            x.update(
                suite=module,
                case=idx,
                cohort=batch.split("-")[1],
                first=orig["outcome"],
                outcome=orig["outcome"],
                targets=getattr(case, "apps", getattr(case, "route", ())),
            )
            for k in ("foreground", "vin_delta", "released", "ipc", "elapsed"):
                if k in orig:
                    x[k] = orig[k]
            if state == "done" and (
                (module == "selectors67" and x["first"] in ("missed-close", "answer"))
                or (module == "pairs67" and x["first"] == "missing-receipt")
            ):
                answer, trace = d.binding(
                    db, sid, orig["job"], case, d.request_key(batch, orig["case"], True)
                )
                try:
                    suite.grade(idx, answer, trace, x["steps"], x["foreground"], "")
                    x["outcome"] = "ok"
                except AssertionError as exc:
                    if x["first"] == "missing-receipt" and str(exc) == "settings-restore":
                        x["outcome"] = "settings-route"
            results.append(x)
    for name in orders.CASES:
        f = ROOT / ("orders67-" + name + ".log")
        if not f.exists():
            continue
        raw = f.read_text()
        jid = int(re.search(r"start " + name + r" job (\d+)", raw)[1])
        row, x = read(db, jid, "合成联调 64 %")
        sid, state, answer, trace, text, posts, key, _, label = row
        stem = re.search(r"\b(m[0-9a-f]{16})\.jpg", text)[1]
        task, expected = orders.assignment(name, stem)
        assert text == "agent-goal " + task and "restored previous session" in raw
        x.update(suite="orders67", case=name, cohort="A", targets=[], first=raw.splitlines()[-1])
        try:
            assert state == "done"
            orders.check_result(name, x["steps"], trace, answer, expected)
            x.update(outcome="ok", result=expected)
        except orders.Invalid as err:
            x.update(outcome=str(err))
        results.append(x)
    assert len({x["job"] for x in results}) == len(results)
    return sorted(results, key=lambda x: x["job"])


def review(rows):
    inventory = {
        r["app"]
        for r in map(json.loads, (ROOT / "offscreen67.jsonl").read_text().splitlines())
        if r.get("ok")
    }
    assert len(inventory) == 51
    groups = {}
    for name, group in [
        ("first", [x for x in rows if x["cohort"] == "A"]),
        ("additional", [x for x in rows if x["cohort"] != "A"]),
        ("all", rows),
    ]:
        receipts = [r for x in group for r in x["receipts"]]
        opened = {r["app"] for r in receipts if r["op"] == "open_app"}
        changed = {r["app"] for r in receipts if r["op"] == "tap_control"}
        done = [x for x in group if x["state"] == "done"]
        ok = [x for x in group if x["outcome"] == "ok"]
        observed = {a for x in group for a in x.get("foreground", ())}
        vin = {k for x in group for k, v in x.get("vin_delta", {}).items() if v > 0}
        counts = collections.Counter(x["suite"] for x in group)
        groups[name] = dict(
            n=len(group),
            ok=len(ok),
            reported_done=len(done),
            posts=sum(x["posts"] for x in group),
            http=sum((collections.Counter(x["http"]) for x in group), collections.Counter()),
            tools=sum(len(x["steps"]) for x in group),
            opened=len(opened),
            entered_and_observed=len(opened & observed),
            tapped=len(changed),
            no_tap=sorted(inventory - changed),
            apps_in_pass=len({r["app"] for x in ok for r in x["receipts"]}),
            vin_apps=len(vin),
            released=sum(x.get("released", False) for x in group),
            taps=sum(r["op"] == "tap_control" for r in receipts),
            suites={k: [sum(x["suite"] == k for x in ok), v] for k, v in counts.items()},
        )
    return groups


if __name__ == "__main__":
    assert __debug__ and sys.flags.isolated
    with sqlite3.connect("file:/var/lib/minicpm-go/go.db?mode=ro", uri=True) as db:
        rows = collect(db)
    groups = review(rows)
    print(json.dumps(groups, ensure_ascii=False, indent=1))
    (ROOT / "audit67.json").write_text(
        json.dumps(dict(summary=groups, records=rows), ensure_ascii=False, indent=1) + "\n"
    )
