"""Replay the fixed apps66 set, or audit saved board evidence without a model.

python3 -IBu tests/recheck_apps.py --paid --batch b    # b/c main, D transfer
python3 -IB tests/recheck_apps.py --audit --batch b    # b, c, A, B or D
python3 -IB tests/recheck_apps.py --self-test

The original on-board verdict remains authoritative. The audit lists verified
open receipts in order, including repeats and partial visits on failed jobs.
Original live foreground samples are only retained as a count and a verdict.
"""

import argparse
from contextlib import closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import suite_file

PINS = {
    "apps66": "7d124524ff2520b91f97c3c8e7e7b36379563e3b004bbdbf891f49fe8626a223",
    "transfer66": "d905bb9042ae4c1f96a8fe8616548d62236b45b20815d6f290f533c732c9f996",
}
REPLAY, TRANSFER = ("b", "c", "e", "g"), ("A", "B", "D", "F", "H")
DB = "file:/var/lib/minicpm-go/go.db?mode=ro"
STATES = {"done", "failed", "paused", "cancelled", "canceled", "running", "queued"}
OUTCOMES = set(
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


def load(batch):
    require(batch in REPLAY + TRANSFER)
    name = "apps66" if batch in REPLAY else "transfer66"
    source = HERE / suite_file(name)
    require(hashlib.sha256(source.read_bytes()).hexdigest() == PINS[name])
    spec = importlib.util.spec_from_file_location("_recheck_" + name, source)
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    suite.verify()
    grader = suite if batch in REPLAY else suite.g
    driver = suite.d
    driver.CASES, driver.APPS = suite.CASES, grader.TITLES
    driver.SCREENS, driver.evaluate = grader.SCREENS, grader.evaluate
    return suite, grader, name + "-" + batch, HERE.parent / name


def private(path, directory=False):
    info = path.lstat()
    require(info.st_uid == 0 and not info.st_mode & 0o077)
    if directory:
        require(stat.S_ISDIR(info.st_mode))
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size < 1048576)
    return path


def replay(args):
    import fcntl

    require(args.batch in REPLAY or args.batch in ("D", "F", "H"))
    suite, grader, batch, folder = load(args.batch)
    require(suite.d.evaluate is grader.evaluate and suite.d.CASES is suite.CASES)
    args.batch = batch
    args.count = len(suite.CASES) if args.count is None else args.count
    args.max_posts = suite.LIMIT if args.max_posts is None else args.max_posts
    require(1 <= args.count <= len(suite.CASES) and 1 <= args.max_posts <= suite.LIMIT)
    os.umask(0o077)
    folder.mkdir(mode=0o700, exist_ok=True)
    private(folder, True)
    import device_acceptance
    import session

    # Same lock as the original suite. Each suffix gets a new request namespace,
    # reserved session name, marker, quota ledger and append-only result file.
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(
            set(grader.TITLES) <= {x["id"] for x in device_acceptance.list_apps()}
            and session.verified_port(grader.S)
            and all(device_acceptance.verified(k) for k in grader.TITLES if k != grader.S)
        )
        print(
            json.dumps(
                dict(
                    batch=batch,
                    suite=suite.SUITE,
                    grader=PINS["apps66"],
                    driver=grader.DRIVER,
                    cases=len(suite.CASES),
                    apps=len(grader.TITLES),
                    cap=args.max_posts,
                )
            ),
            flush=True,
        )
        return suite.d.batch_run(grader.Board(device_acceptance), args, folder)


def inspect(suite, grader, batch, db, marker, lines):
    d = suite.d
    sid = marker["sid"]
    require(isinstance(sid, str) and re.fullmatch("[1-9][0-9]{0,17}", sid))
    require(marker == dict(sid=sid, suite=suite.SUITE))
    require(
        db.execute("SELECT id FROM sessions WHERE name=?", ("独立验收 64 " + batch,)).fetchall()
        == [(int(sid),)]
    )
    seen, posts = d.ledger(db, sid, batch, suite.LIMIT)
    records = {}
    for line in lines:
        row = d.read_json(line)
        require(row["batch"] == batch)
        if "case" not in row:
            require("attempted" in row and "passed" in row)
            continue
        i = row["case"]
        require(
            type(i) is int
            and i in seen
            and i not in records
            and type(row["job"]) is int
            and row["job"] == seen[i][0]
        )
        records[i] = row
    require(records.keys() == seen.keys())
    cases = []
    for i in sorted(records):
        row, case = records[i], suite.CASES[i - 1]
        jid, used = seen[i]
        match = db.execute(
            "SELECT j.state,t.trace FROM jobs j JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
            "JOIN events e ON e.id=t.user_event AND e.sid=t.sid "
            "WHERE j.sid=? AND j.id=? AND j.kind='chat' AND j.text=? AND t.request_id=? "
            "AND e.kind='user' AND e.text=? AND t.photo='' AND t.retry_of IS NULL",
            (sid, jid, "agent-goal " + case.prompt, d.request_key(batch, i), case.prompt),
        ).fetchall()
        require(len(match) == 1)
        state, trace = match[0]
        require(
            state in STATES and row.get("state", state) == state and row.get("posts", used) == used
        )
        answers = db.execute(
            "SELECT a.request_id,e.kind='user' AND e.text=? FROM turn_answers a "
            "LEFT JOIN events e ON e.id=a.event_id AND e.sid=a.sid WHERE a.sid=? AND a.job=?",
            (case.reply, sid, jid),
        ).fetchall()
        reply_key = d.request_key(batch, i, True)
        if answers or (case.reply and state == "done"):
            require(case.reply and answers == [(reply_key, 1)])
        steps = d.steps(db, sid, jid)
        require(row.get("tools", len(steps)) == len(steps))
        opened = []
        for raw in re.findall(r"(?m)^open_app → [^{}\n]*(\{[^\n]+\})$", trace):
            page = d.read_json(raw)
            grader.inspect_page(page)
            opened.append(page["app"])
        require(len(opened) == steps.count(("open_app", "done")))
        outcome = row["outcome"] if row["outcome"] in OUTCOMES else "unverified"
        windows = row.get("windows")
        require(windows is None or (type(windows) is int and 0 <= windows <= 1024))
        # In the pinned grader only the final answer can fail after all live
        # execution checks. Do not manufacture a question or foreground trace
        # to re-grade a past run. Never promote an answer failure to a pass.
        executed = outcome in ("ok", "answer-mismatch")
        if executed:
            require(state == "done" and used > 0 and opened and len(opened) == windows)
            require(d.binding(db, sid, jid, case, reply_key)[1] == trace)
            require(
                all(
                    (tool in grader.TOOLS and status == "done")
                    or (case.question and (tool, status) == ("go_ask", "review"))
                    for tool, status in steps
                )
            )
        cases.append(
            dict(
                case=i,
                apps=opened,
                windows=windows,
                state=state,
                executed=executed,
                outcome=outcome,
                posts=used,
                tools=len(steps),
            )
        )
    return dict(
        batch=batch,
        cases=cases,
        attempted=len(cases),
        held=len(suite.CASES) - len(cases),
        posts=posts,
        passed=sum(c["outcome"] == "ok" for c in cases),
        executed=sum(c["executed"] for c in cases),
        apps=sorted({app for c in cases for app in c["apps"]}),
    )


def audit(suffix):
    import fcntl

    suite, grader, batch, folder = load(suffix)
    private(folder, True)
    with private(folder / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        marker = suite.d.read_json(private(folder / (batch + ".json")).read_text("utf-8"))
        lines = private(folder / (batch + ".jsonl")).read_text("utf-8").splitlines()
        with closing(sqlite3.connect(DB, uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return inspect(suite, grader, batch, db, marker, lines)


def self_test():
    keys = set()
    for suffix in REPLAY + TRANSFER:
        suite, grader, batch, folder = load(suffix)
        require(suite.d.CASES is suite.CASES and suite.d.evaluate is grader.evaluate)
        require(len(suite.CASES) == (8 if suffix in REPLAY else 6))
        require(folder.name + "-" + suffix == batch)
        for i in range(1, len(suite.CASES) + 1):
            for reply in (False, True):
                key = suite.d.request_key(batch, i, reply)
                require(key not in keys)
                keys.add(key)
    suite, _, _, _ = load("b")
    require(
        keys.isdisjoint(
            suite.d.request_key(k, i, r)
            for k in ("apps66-old", "apps66-new")
            for i in range(1, 9)
            for r in (False, True)
        )
    )
    suite.self_test()
    load("A")[0].self_test()
    print("PASS", len(REPLAY + TRANSFER), "isolated batches", len(keys), "distinct request keys")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--paid", action="store_true")
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--batch", choices=REPLAY + TRANSFER)
    parser.add_argument("--count", type=int)
    parser.add_argument("--max-posts", type=int)
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    require(
        __debug__
        and sys.flags.isolated
        and sys.flags.dont_write_bytecode
        and sys.platform == "linux"
        and os.getuid() == 0
        and args.batch
    )
    if args.paid:
        return replay(args)
    require(args.count is None and args.max_posts is None)
    print(json.dumps(audit(args.batch), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print('{"error":"recheck-unverified"}', flush=True)
        sys.exit(2)
