"""Read-only receipt audit. python3 -IB tests/audit_apps.py --batch old|new"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "apps66"
DB = "file:/var/lib/minicpm-go/go.db?mode=ro"
PIN = "7d124524ff2520b91f97c3c8e7e7b36379563e3b004bbdbf891f49fe8626a223"
STATES = {"done", "failed", "paused", "cancelled", "canceled", "running", "queued"}
SCORES = set(
    """
ok unexpected-question transport throttle-or-cap agent-incomplete no-reserved-post
event-link answer-link wrong-clarification unplanned-or-failed tool-receipt-mismatch
unconfirmed-exit missing-receipt bad-receipt invalid-trace wrong-header bad-revision
missing-public-control missing-selection missing-mode wrong-sheet readback-mismatch
window-observation missing-condition wrong-route-or-repeat answer-mismatch
not-back-in-chat user-active wrong-foreground session-changed deadline unplanned-tool
""".split()
)


def require(ok):
    if not ok:
        raise ValueError("unverified")


def private(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and info.st_size < 1048576
    )
    return path


def audit(suite, db, batch, marker, lines):
    driver = suite.d
    driver.CASES = suite.CASES
    require(batch in ("apps66-old", "apps66-new") and marker.get("suite") == suite.SUITE)
    sid = marker["sid"]
    require(isinstance(sid, str) and re.fullmatch("[1-9][0-9]{0,17}", sid))
    require(
        db.execute("SELECT id FROM sessions WHERE name=?", ("独立验收 64 " + batch,)).fetchall()
        == [(int(sid),)]
    )
    seen, _ = driver.ledger(db, sid, batch, suite.LIMIT)
    rows = {}
    for line in lines:
        row = driver.read_json(line)
        require(row["batch"] == batch)
        if "case" not in row:
            require("attempted" in row and "passed" in row)
            continue
        i = row["case"]
        require(
            type(i) is int
            and i in seen
            and i not in rows
            and type(row["job"]) is int
            and row["job"] == seen[i][0]
        )
        rows[i] = row
    require(rows.keys() == seen.keys())
    result = []
    for i in sorted(rows):
        row, case = rows[i], suite.CASES[i - 1]
        jid = row["job"]
        # All identity checks are SQL predicates. No user text is selected.
        match = db.execute(
            "SELECT j.state,t.trace FROM jobs j JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
            "JOIN events e ON e.id=t.user_event AND e.sid=t.sid "
            "WHERE j.sid=? AND j.id=? AND j.kind='chat' AND j.text=? AND t.request_id=? "
            "AND e.kind='user' AND e.text=? AND t.photo='' AND t.retry_of IS NULL",
            (sid, jid, "agent-goal " + case.prompt, driver.request_key(batch, i), case.prompt),
        ).fetchall()
        require(len(match) == 1)
        state, trace = match[0]
        require(
            state in STATES
            and row.get("state", state) == state
            and row.get("posts", seen[i][1]) == seen[i][1]
        )
        answers = db.execute(
            "SELECT a.request_id,e.kind='user' AND e.text=? FROM turn_answers a "
            "JOIN events e ON e.id=a.event_id AND e.sid=a.sid WHERE a.sid=? AND a.job=?",
            (case.reply, sid, jid),
        ).fetchall()
        if answers or (case.reply and state == "done"):
            require(case.reply and answers == [(driver.request_key(batch, i, True), 1)])
        steps = driver.steps(db, sid, jid)
        require(row.get("tools", len(steps)) == len(steps))
        opened = []
        for raw in re.findall(r"(?m)^open_app → [^{}\n]*(\{[^\n]+\})$", trace):
            page = driver.read_json(raw)
            suite.inspect_page(page)
            opened.append(page["app"])
        require(len(opened) == steps.count(("open_app", "done")))
        score = row["outcome"] if row["outcome"] in SCORES else "unverified"
        if score == "ok":
            require(state == "done" and row["windows"] == len(opened) and opened and seen[i][1] > 0)
        result.append(dict(case=i, apps=opened, state=state, outcome=score))
    return dict(
        batch=batch,
        cases=result,
        passed=sum(c["outcome"] == "ok" for c in result),
        apps=sorted({app for c in result for app in c["apps"]}),
    )


def main():
    require(
        sys.flags.isolated
        and sys.flags.dont_write_bytecode
        and sys.platform == "linux"
        and os.getuid() == 0
        and sys.argv[1:] in (["--batch", "old"], ["--batch", "new"])
    )
    import fcntl

    require(hashlib.sha256((HERE / "app_trials.py").read_bytes()).hexdigest() == PIN)
    sys.path.insert(0, str(HERE))
    import app_trials

    batch = "apps66-" + sys.argv[2]
    info = ROOT.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077)
    with private(ROOT / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        marker = app_trials.d.read_json(private(ROOT / (batch + ".json")).read_text("utf-8"))
        lines = private(ROOT / (batch + ".jsonl")).read_text("utf-8").splitlines()
        with closing(sqlite3.connect(DB, uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return audit(app_trials, db, batch, marker, lines)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), separators=(",", ":")))
    except Exception:
        print('{"error":"audit-unverified"}')
        sys.exit(2)
