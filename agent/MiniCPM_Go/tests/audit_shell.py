"""Board-only, read-only cross-check. Does not change original grades."""

import dataclasses
import json
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__":
    assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.platform == "linux"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import generalize
    import check_followup

    db = sqlite3.connect("file:/var/lib/minicpm-go/go.db?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    assert sys.argv[1:] in ([], ["--verify66d"], ["--verify66e"], ["--verify66f"], ["--verify66g"])
    report = []
    drivers = (
        ("c", generalize),
        ("transfer-shell-C", check_followup.transfer.g),
        ("check66c-general", check_followup.fresh),
    )
    if sys.argv[1:]:
        drivers = tuple((f"{sys.argv[1][2:]}-{i}", d) for i, (_, d) in enumerate(drivers, 1))
    for batch, driver in drivers:
        for i, case in enumerate(driver.CASES, 1):
            req_id = driver.h.request_key("generalize66-" + batch, i)
            rows = db.execute(
                "SELECT j.id,j.sid,j.state,t.trace,j.output,b.used FROM jobs j "
                "JOIN sessions s ON s.id=j.sid JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
                "JOIN turn_post_budget b ON b.job=j.id WHERE t.request_id=? AND j.text=? AND s.name=?",
                (req_id, "agent-goal " + case.prompt, f"独立验证 66 {batch} {i:02}"),
            ).fetchall()
            assert len(rows) == 1
            jid, sid, state, trace, answer, posts = rows[0]
            steps = driver.h.steps(db, sid, jid)
            assert all(t in ("bash", "write_file", "go_ask") for t, _ in steps)
            status = dict(
                batch=batch,
                case=i,
                job=jid,
                state=state,
                posts=posts,
                steps=len(steps),
                failures=sum(x[1] == "nonzero" for x in steps),
            )
            if state == "done":
                assert driver.h.binding(db, sid, jid, case, "") == (answer, trace)
                grade = driver.score(case, answer, trace, steps)
                status.update(grade)
                # A bash invoked under /bin/sh uses 'division by 0'.
                # Keep this portability diagnostic separate from strict results.
                if grade["outcome"] == "reproduction" and case.diagnostic == "zero":
                    probe = dataclasses.replace(case, diagnostic="division by 0")
                    if driver.score(probe, answer, trace, steps)["outcome"] == "ok":
                        status["diagnostic_spelling"] = "division by 0"
            else:
                status["outcome"] = "incomplete"
            if not case.program:
                status["no_tools"] = not steps
            report.append(status)
    print(json.dumps(report, sort_keys=True))
    db.close()
