"""Fresh private SQLite only, never the production DB. Never requests a reboot.
Run as minicpm-go with -IB. See docs/task_recovery.md.
"""

from contextlib import closing
import json
import os
from pathlib import Path
import pwd
import secrets
import sqlite3
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_service_recovery import dump, install_guards, journal, require, running, seed

BOOT = Path("/proc/sys/kernel/random/boot_id")
READY = "qa52.json"


def query_one(db, sql, args=()):
    return db.execute(sql, args).fetchone()[0]


def fixture(db, jid, *, ask=False, answered=False, phase="running", mutation=None, **more):
    seed(
        db,
        jid,
        pending=ask,
        cp="ask" if ask else "v51",
        receipt="review" if ask else "done",
        phase=phase,
        **more,
    )
    snap = json.loads(query_one(db, "SELECT context FROM agent_resume WHERE job=?", (jid,)))
    snap["request"] = "agent-goal 合成检查点"
    if ask:
        snap["messages"][-1]["content"] = dump({"state": "review", "question": "输入"})
    if mutation:
        mutation(snap)
    db.execute(
        "UPDATE agent_resume SET context=?, answer=? WHERE job=?",
        (dump(snap), "合成答案" if answered else "", jid),
    )


def prepare(binary, root):
    admin = secrets.token_hex(32)
    for path, token in (("admin.token", admin), ("voice.token", secrets.token_hex(32))):
        with (root / path).open("x", encoding="ascii") as fp:
            fp.write(token)
    with running(binary, root, admin):
        pass
    with closing(sqlite3.connect(root / "go.db", timeout=4)) as db:
        db.execute("PRAGMA synchronous=FULL")
        install_guards(db)
        with db:
            fixture(db, 1)
            fixture(db, 2, ask=True)
            fixture(db, 3, ask=True, answered=True)
            fixture(db, 4, ask=True, answered=True, phase="queued")
            fixture(db, 5, ask=True, phase="queued")
            fixture(db, 6, phase="queued", future=True)
            fixture(db, 7, mutation=lambda s: s.update(request="agent-goal 不同任务"))
            fixture(db, 8, mutation=lambda s: s["messages"][-1].update(tool_call_id="different"))
            fixture(db, 9, mutation=lambda s: s["messages"][-1].update(content='{"error":"test"}'))
            fixture(db, 10, mutation=lambda s: s.update(cp="view"))
            fixture(
                db,
                11,
                ask=True,
                answered=True,
                mutation=lambda s: s["messages"][-1].update(
                    content='{"state":"review","question":"另一次提问"}'
                ),
            )
            fixture(db, 12, phase="cancelled")
            fixture(db, 13, ask=True, phase="paused")
            fixture(db, 14, phase="queued")
            fixture(db, 15, phase="queued")
            db.execute("DELETE FROM agent_resume WHERE job=15")
            fixture(db, 16, phase="queued")
            db.execute("DELETE FROM agent_steps WHERE job=16")
            fixture(db, 17, phase="queued")
            db.execute("UPDATE agent_resume SET cursor=0,context='' WHERE job=17")
            db.execute("DELETE FROM agent_steps WHERE job=17")
            fixture(db, 18, ask=True, phase="queued", answered=True, partial=True)
            fixture(db, 19, future=True)
            fixture(db, 20, rounds=32)
            db.execute("UPDATE jobs SET due=4102444800 WHERE state='queued'")
        snapshot = {"version": 52, "boot": BOOT.read_text().strip(), "steps": journal(db)}
    (root / "probe.txt").write_text("committed-once", encoding="ascii")
    with (root / READY).open("x", encoding="ascii") as fp:
        fp.write(dump(snapshot))
    for name in ["admin.token", "voice.token", "go.db", "probe.txt", READY, "."]:
        fd = os.open(root / name, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    print(dump({"phase": "prepared", "synthetic_jobs": 20, "workers_allowed": False}))


def verify(binary, root, reboot):
    for name in ("go.db", "admin.token", "voice.token", "probe.txt", READY):
        info = (root / name).lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o077,
            "unexpected private fixture",
        )
    snap = json.loads((root / READY).read_text(encoding="ascii"))
    require(snap["version"] == 52 and len(snap["steps"]) == 21, "wrong fixture")
    if reboot:
        require(snap["boot"] != BOOT.read_text().strip(), "boot did not change")
    admin = (root / "admin.token").read_text(encoding="ascii")
    expected = {i: "failed" for i in range(1, 21)}
    expected.update({i: "queued" for i in (1, 3, 4, 14, 17)})
    expected.update({2: "paused", 5: "paused", 12: "cancelled", 13: "paused"})
    with closing(sqlite3.connect(root / "go.db", timeout=4)) as db:
        require(
            query_one(
                db,
                "SELECT count(*) FROM sqlite_master WHERE type='trigger' AND "
                "name IN ('test_requeued','no_worker')",
            )
            == 2,
            "missing dispatch guards",
        )
        for crash in (True, False):
            with running(binary, root, admin, crash=crash):
                states = dict(db.execute("SELECT id,state FROM jobs"))
                require(states == expected, "unexpected state " + str(states))
                require(
                    set(dict(db.execute("SELECT * FROM test_queue_log"))) == {1, 3},
                    "unexpected requeue",
                )
                require(dump(journal(db)) == dump(snap["steps"]), "tool ledger replayed")
                for jid, rounds, answer in (
                    (1, 1, ""),
                    (2, 0, ""),
                    (3, 1, "合成答案"),
                    (4, 0, "合成答案"),
                    (5, 0, ""),
                    (13, 0, ""),
                    (14, 0, ""),
                    (17, 0, ""),
                ):
                    row = db.execute(
                        "SELECT rounds,answer FROM agent_resume WHERE job=?", (jid,)
                    ).fetchone()
                    require(row == (rounds, answer), "bad answer or budget for " + str(jid))
                require(
                    query_one(
                        db,
                        "SELECT count(*) FROM agent_resume r JOIN jobs j ON j.id=r.job "
                        "WHERE j.state='failed'",
                    )
                    == 0,
                    "failed resume still live",
                )
        require(query_one(db, "PRAGMA quick_check") == "ok", "SQLite integrity")
    require((root / "probe.txt").read_text(encoding="ascii") == "committed-once", "marker changed")
    require(not (root / "desktop.request").exists(), "unexpected desktop request")
    print(
        dump(
            {
                "ok": True,
                "synthetic_jobs": 20,
                "changed_boot": reboot,
                "requeued_once": [1, 3],
                "preserved_answers": [3, 4],
                "unchanged_receipts": len(snap["steps"]),
                "service_starts_checked": 2,
                "workers_allowed": False,
            }
        )
    )


if __name__ == "__main__":
    require(
        len(sys.argv) in (2, 4),
        "service52 [--prepare-reboot|--verify-reboot /var/tmp/minicpm-go-recovery52-X]",
    )
    require(
        os.geteuid() != 0 and pwd.getpwuid(os.geteuid()).pw_name == "minicpm-go",
        "run as minicpm-go",
    )
    binary = Path(sys.argv[1])
    require(
        binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK),
        "absolute executable",
    )
    binary = binary.resolve(strict=True)
    os.umask(0o077)
    if len(sys.argv) == 2:
        with tempfile.TemporaryDirectory(prefix="qa52-recovery-", dir="/tmp") as tmp:
            prepare(binary, Path(tmp))
            verify(binary, Path(tmp), False)
    else:
        op, root = sys.argv[2], Path(sys.argv[3])
        require(
            op in ("--prepare-reboot", "--verify-reboot")
            and root.parent == Path("/var/tmp")
            and root.name.startswith("minicpm-go-recovery52-"),
            "invalid reboot test directory",
        )
        if op == "--prepare-reboot" and not os.path.lexists(root):
            root.mkdir(mode=0o700, exist_ok=False)
        info = root.lstat()
        require(
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700,
            "private fixture directory required",
        )
        if op == "--prepare-reboot":
            # Some firmware restricts /var/tmp to root. Permit a fresh, empty
            # directory created for this UID without loosening parent access.
            require(not any(root.iterdir()), "fixture already in use")
            prepare(binary, root)
        else:
            verify(binary, root, True)
