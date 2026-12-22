"""Read only frozen QA sessions. Never re-score a failure or infer a foreground sample."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys


def inspect(db, root, suite, group, tag):
    suite.verify()
    d = suite.d
    batch = group + "-" + tag
    prefix = root / group / batch
    marker = json.loads(prefix.with_suffix(".json").read_text())
    sid = marker["sid"]
    assert marker == dict(sid=sid, suite=suite.SUITE)
    assert db.execute(
        "SELECT id FROM sessions WHERE name=?", ("独立验收 64 " + batch,)
    ).fetchall() == [(int(sid),)]
    d.CASES = suite.CASES
    ledger, n = d.ledger(db, sid, batch, suite.LIMIT)
    rows = [json.loads(line) for line in prefix.with_suffix(".jsonl").read_text().splitlines()]
    total = rows.pop()
    assert total["posts"] == n and len(ledger) == len(rows) == len(suite.CASES)
    result = []
    for i, (row, trial) in enumerate(zip(rows, suite.CASES), 1):
        jid, used = ledger[i]
        assert row["batch"] == batch and (row["case"], row["job"]) == (i, jid)
        if "posts" not in row:
            # An interrupted attempt is still a failure. The budget ledger
            # is authoritative for charges even when the live guard stopped.
            assert row["outcome"] != "ok"
        else:
            assert row["posts"] == used
        item = dict(job=jid, case=i, batch=batch, outcome=row["outcome"], posts=used)
        matches = db.execute(
            "SELECT j.state,t.trace FROM jobs j JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
            "WHERE j.sid=? AND j.id=? AND j.text=? AND j.kind='chat' AND t.request_id=? "
            "AND t.photo='' AND t.retry_of IS NULL",
            (sid, jid, "agent-goal " + trial.prompt, d.request_key(batch, i)),
        ).fetchall()
        assert len(matches) == 1 and ("state" not in row or matches[0][0] == row["state"])
        steps = d.steps(db, sid, jid)
        assert "tools" not in row or len(steps) == row["tools"]
        trace = matches[0][1]
        pages = [
            d.read_json(raw) for raw in re.findall(r"(?m)^open_app → [^{}\n]*(\{[^\n]+\})$", trace)
        ]
        for page in pages:
            suite.g.inspect_page(page)
        item.update(apps=[p["app"] for p in pages], titles=[p["title"] for p in pages])
        assert len(pages) == steps.count(("open_app", "done"))
        if row["outcome"] == "ok":
            answer, history = d.binding(db, sid, jid, trial, "")
            assert history == trace and row["state"] == "done" and row["windows"] == len(pages) == 2
            assert steps[:2] == [("write_file", "done"), ("bash", "done")]
            assert steps.count(("bash", "done")) == 1
            number = d.check_program(trial, trace)
            route = trial.windows
            if trial.cutoff:
                route = (route[0], route[1 if number < trial.cutoff else 2])
            assert tuple(item["apps"]) == route and str(number) in answer
            item.update(stdout=number, random=not trial.answer)
        result.append(item)
    return result


if __name__ == "__main__":
    assert (
        __debug__
        and sys.flags.isolated
        and sys.flags.dont_write_bytecode
        and sys.platform == "linux"
    )
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    import novel_terminal
    import holdout_conditional

    with closing(sqlite3.connect("file:/var/lib/minicpm-go/go.db?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        root = here.parent
        first = inspect(db, root.parent / "chat66d", novel_terminal.m, "mixed66", "A")
        second = inspect(db, root.parent / "chat66e", novel_terminal.m, "mixed66", "B")
        fresh = inspect(db, root.parent / "chat66e", novel_terminal, "novel66e", "A")
        stage = root.parent / "chat66f"
        repeat = inspect(db, stage, novel_terminal.m, "mixed66", "fA")
        prior = inspect(db, stage, novel_terminal, "novel66e", "B")
        new = inspect(db, stage, holdout_conditional, "hold66f", "A")
        result = first + second + fresh + repeat + prior + new
        if root.name == "chat66g":
            import holdout_programs

            result += inspect(db, root, novel_terminal.m, "mixed66", "gA")
            result += inspect(db, root, novel_terminal, "novel66e", "gA")
            result += inspect(db, root, holdout_conditional, "hold66f", "B")
            result += inspect(db, root, holdout_programs, "last66g", "A")
        print(json.dumps(result, ensure_ascii=False, indent=2))
