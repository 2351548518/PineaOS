"""Verify actual native service boot and interruption handling with synthetic SQLite.

runuser -u minicpm-go -- /usr/local/bin/python3 -IB /run/minicpm-native48-tests/qa_service_recovery.py /run/minicpm-native48-tests/service51

This test owns a fresh 0700 directory. A test-only SQLite trigger records
requeues and defers the next claim. A second trigger forbids launching any
worker. No MAP credential, installed server, agent or user files are used.
"""

from contextlib import contextmanager, closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import pwd
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@contextmanager
def running(binary, root, admin, crash=False):
    require(not (root / "map.key").exists(), "test must stay offline")
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    require(port > 1024 and port != 18766, "unsafe test port")
    proc = subprocess.Popen(
        [str(binary), str(port)],
        cwd=str(root),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(root), "TMPDIR": str(root), "LANG": "C.UTF-8"},
    )
    try:
        deadline = time.monotonic() + 8
        while True:
            require(proc.poll() is None, "test service exited before startup")
            require(time.monotonic() < deadline, "test service startup timeout")
            try:
                with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
                    conn.request(
                        "POST",
                        "/v1/background",
                        b"{}",
                        {"X-Go-Token": admin, "Content-Type": "application/json"},
                    )
                    reply = conn.getresponse()
                    require(reply.status == 200, "test server not authenticated")
                    require(
                        int(json.loads(reply.read(262144))["pid"]) == proc.pid,
                        "unexpected test process",
                    )
                break
            except ConnectionRefusedError:
                time.sleep(0.02)
        yield
        require(proc.poll() is None, "test server stopped unexpectedly")
        proc.send_signal(signal.SIGKILL if crash else signal.SIGTERM)
        expected = -signal.SIGKILL if crash else 0
        require(proc.wait(timeout=6) == expected, "test service exit status")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)


def install_guards(db):
    db.executescript("""
      CREATE TABLE test_queue_log (job INTEGER PRIMARY KEY, submitted_due INTEGER);
      CREATE TRIGGER test_requeued AFTER UPDATE OF state ON jobs
      WHEN OLD.state='running' AND NEW.state='queued'
      BEGIN
        INSERT INTO test_queue_log VALUES(NEW.id,NEW.due);
        UPDATE jobs SET due=4102444800 WHERE id=NEW.id;
      END;
      CREATE TRIGGER no_worker BEFORE UPDATE OF state ON jobs
      WHEN NEW.state='running' AND OLD.state='queued'
      BEGIN
        SELECT RAISE(ABORT,'test worker claim prohibited');
      END;
    """)


def seed(
    db,
    jid,
    *,
    cp="v51",
    phase="running",
    receipt="done",
    rounds=0,
    sid=1,
    cursor=1,
    pending=False,
    future=False,
    legacy=False,
    partial=False,
):
    text = "合成任务" if legacy else "agent-goal 合成检查点"
    db.execute(
        "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify)"
        " VALUES(?,1,'chat',?,'Local',?,0,0,0,4)",
        (jid, text, phase),
    )
    tool = "go_ask" if pending else "go_files"
    call = {"id": "demo", "type": "function", "function": {"name": tool, "arguments": "{}"}}
    question = "输入" if pending else ""
    messages = [
        {"role": "system", "content": "fixture"},
        {"role": "user", "content": "合成检查点"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "demo", "content": dump({"state": receipt})},
    ]
    saved = (
        dump(
            {
                "cp": cp,
                "job": str(jid),
                "sid": str(sid),
                "step": "1",
                "call": "demo",
                "messages": messages,
                "workspace": {},
                "trace": "",
                "created": [],
                "used": [],
                "pending": "0",
                "ran": "0",
            }
        )
        if cp
        else ""
    )
    db.execute(
        "INSERT INTO agent_resume(job,sid,cursor,question,answer,context,rounds)"
        " VALUES(?,?,?,?,'',?,?)",
        (jid, sid, cursor, question, saved, rounds),
    )
    db.execute("INSERT INTO agent_steps VALUES(?,1,1,1,?,?,7,1)", (jid, tool, receipt))
    if future:
        db.execute("INSERT INTO agent_steps VALUES(?,1,2,1,'bash','running',0,2)", (jid,))
    if partial:
        db.execute("INSERT INTO agent_steps VALUES(?,1,1,2,'ui.tap','unknown',1,1)", (jid,))


def journal(db):
    return db.execute("SELECT * FROM agent_steps ORDER BY job,seq,ord").fetchall()


def verify(db, expected, resumed, receipts):
    states = dict(db.execute("SELECT id,state FROM jobs"))
    require(states == expected, "unexpected recovery states " + str(states))
    submitted = dict(db.execute("SELECT job,submitted_due FROM test_queue_log"))
    require(set(submitted) == set(resumed), "wrong requeue set")
    require(all(0 < due < 4102444800 for due in submitted.values()), "invalid continuation due")
    for jid in resumed:
        row = db.execute(
            "SELECT cursor,rounds,context FROM agent_resume WHERE job=?", (jid,)
        ).fetchone()
        require(row[:2] == (1, 1) and json.loads(row[2])["job"] == str(jid), "lost cursor")
    require(journal(db) == receipts, "receipt modified or duplicated on recovery")
    require(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "test DB integrity")


def run(binary, root):
    admin = secrets.token_hex(32)
    for name, token in (("admin.token", admin), ("voice.token", secrets.token_hex(32))):
        with (root / name).open("x", encoding="ascii") as handle:
            handle.write(token)
    with running(binary, root, admin):
        pass
    dbfile = root / "go.db"
    require(dbfile.is_file() and not dbfile.is_symlink(), "private schema missing")
    probe = root / "files" / "1" / "single.txt"
    probe.parent.mkdir(exist_ok=True)
    probe.write_bytes(b"already-committed\n")
    with closing(sqlite3.connect(dbfile, timeout=4)) as db:
        install_guards(db)
        with db:
            seed(db, 1)
            seed(db, 2, receipt="running")
            seed(db, 3, cp="view")
            seed(db, 4, cp="")
            seed(db, 5, rounds=32)
            seed(db, 6, sid=2)
            seed(db, 7, future=True)
            seed(db, 8, pending=True, phase="paused", receipt="review", cp="ask")
            seed(db, 9, phase="cancelled")
            seed(db, 10, receipt="unknown")
            seed(db, 11, receipt="nonzero")
            seed(db, 12, cursor=2)
            seed(db, 13, legacy=True, cp="")
            seed(db, 14, partial=True)
            seed(db, 15, receipt="failed")
        expected = {i: "failed" for i in range(1, 16)}
        expected.update({1: "queued", 8: "paused", 9: "cancelled", 13: "paused"})
        receipts = journal(db)
        with running(binary, root, admin):
            verify(db, expected, {1}, receipts)
            # Simulate an interrupted worker with a confirmed last call
            # while the real supervisor is idle, then stop it gracefully.
            with db:
                seed(db, 16)
            receipts = journal(db)
        expected[16] = "queued"
        verify(db, expected, {1, 16}, receipts)
        with running(binary, root, admin, crash=True):
            with db:
                seed(db, 17)
                seed(db, 18, future=True)
            receipts = journal(db)
        require(
            dict(db.execute("SELECT id,state FROM jobs WHERE id>16"))
            == {17: "running", 18: "running"},
            "SIGKILL was handled as a clean stop",
        )
        expected.update({17: "queued", 18: "failed"})
        # A second clean boot must leave the same three continuations and
        # must not replay a single existing action or double-charge rounds.
        for _ in range(2):
            with running(binary, root, admin):
                verify(db, expected, {1, 16, 17}, receipts)
        verify(db, expected, {1, 16, 17}, receipts)
    require(probe.read_bytes() == b"already-committed\n", "synthetic file changed")
    require(not (root / "desktop.request").exists(), "unexpected foreground request")
    print(
        dump(
            {
                "ok": True,
                "boots": 5,
                "synthetic_jobs": len(expected),
                "queued_once": [1, 16, 17],
                "unchanged_receipts": len(receipts),
                "sigterm": True,
                "sigkill": True,
                "workers_allowed": False,
                "external_requests": 0,
            }
        )
    )


if __name__ == "__main__":
    require(len(sys.argv) == 2, "usage: qa_service_recovery.py /absolute/path/to/service51")
    require(
        os.geteuid() != 0 and pwd.getpwuid(os.geteuid()).pw_name == "minicpm-go",
        "run as minicpm-go",
    )
    executable = Path(sys.argv[1])
    require(
        executable.is_absolute() and executable.is_file() and os.access(executable, os.X_OK),
        "expected an absolute path to the native service",
    )
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="qa51-recovery-", dir="/tmp") as directory:
        run(executable.resolve(strict=True), Path(directory).resolve(strict=True))
