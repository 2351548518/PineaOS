"""Offline integration check. Linux: python3 -IB qa_local.py /path/to/go-agent

The process is invoked as the current non-root account with one local job ID.
Only the synthetic queue and scheduler transitions are simulated. All actions
and receipts come from the actual native executable. No model, network or UI.
"""

import json
import math
import os
from pathlib import Path
import resource
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import closing


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE sessions(id INTEGER PRIMARY KEY,name TEXT,active INT,ts INT);
CREATE TABLE events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT);
CREATE INDEX events_by_session ON events(sid,id);
CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,model TEXT,
 state TEXT,due INT,period INT,output TEXT DEFAULT '',ts INT,verify INT NOT NULL DEFAULT 0);
CREATE INDEX job_due ON jobs(state,due);
CREATE TABLE agent_steps(job INTEGER,sid INTEGER,seq INTEGER,ord INTEGER,tool TEXT,
 state TEXT,elapsed INTEGER,ts INTEGER,PRIMARY KEY(job,seq,ord)) WITHOUT ROWID;
CREATE TABLE agent_resume(job INTEGER PRIMARY KEY,sid INTEGER,cursor INTEGER DEFAULT 0,
 question TEXT DEFAULT '',answer TEXT DEFAULT '',context TEXT DEFAULT '',rounds INTEGER DEFAULT 0);
INSERT INTO sessions VALUES(1,'local',1,0),(2,'second',0,0);
"""


def check(value):
    if not value:
        raise AssertionError()


class Suite:
    def __init__(self, exe, root, db):
        self.exe = exe
        self.root = root
        self.db = db
        self.fs = root / "files" / "1"
        self.fs.mkdir(mode=0o700, parents=True)
        self.times = []
        self.db.executescript(SCHEMA)

    def query(self, sql, *args):
        return self.db.execute(sql, args)

    def enqueue(self, command, sid=1):
        now = int(time.time())
        cur = self.query(
            "INSERT INTO jobs(sid,kind,text,model,state,due,period,ts,verify) "
            "VALUES(?,'chat',?,'Local','queued',?,0,?,4)",
            sid,
            command,
            now,
            now,
        )
        jid = cur.lastrowid
        self.query("INSERT INTO agent_resume(job,sid) VALUES(?,?)", jid, sid)
        return jid

    def job(self, jid):
        return self.query("SELECT * FROM jobs WHERE id=?", jid).fetchone()

    def resume(self, jid):
        return self.query("SELECT * FROM agent_resume WHERE job=?", jid).fetchone()

    def steps(self, jid):
        return self.query("SELECT * FROM agent_steps WHERE job=? ORDER BY seq,ord", jid).fetchall()

    def invoke(self, jid, state, *, claim=True):
        if claim:
            changed = self.query(
                "UPDATE jobs SET state='running' WHERE id=? AND state='queued' "
                "AND due<=? AND verify=4",
                jid,
                int(time.time()),
            ).rowcount
            check(changed == 1)
        started = time.perf_counter()
        proc = subprocess.run(
            [self.exe, str(jid)],
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12,
            env={"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin", "HOME": str(self.root)},
        )
        self.times.append((time.perf_counter() - started) * 1000)
        check(proc.returncode >= 0)
        row = self.job(jid)
        check(row["state"] == state)
        if claim and state == "done":
            check(proc.returncode == 0)
        if state in ("done", "failed", "cancelled"):
            check(self.resume(jid) is None)
        steps = self.steps(jid)
        for seq, step in enumerate(steps, 1):
            check(
                (step["seq"], step["ord"], step["sid"]) == (seq, 1, row["sid"])
                and step["elapsed"] >= 0
            )
            check(
                step["state"] == "done"
                or (state == "failed" and seq == len(steps) and step["state"] == "failed")
            )
        return row["output"]

    def finish(self, command, count, state="done"):
        jid = self.enqueue(command)
        result = self.invoke(jid, state)
        check(len(self.steps(jid)) == count)
        return result

    def fail(self, command, count=1):
        return self.finish(command, count, "failed")

    def read(self, name):
        return (self.fs / name).read_text("utf8")

    def case_long_chain(self):
        pieces = ["计算 " + str(i) + "+1 -> 核对 " + str(i + 1) for i in range(32)]
        self.finish("；".join(pieces), 64)

    def case_too_many_steps(self):
        self.fail("新建 never.txt first" + "然后计算 1" * 64, 0)
        check(not (self.fs / "never.txt").exists())

    def case_loop(self):
        code = r"s=0\nfor i in range(1,101):\n    if i%2==0: s+=i\nprint(s)"
        self.finish("新建 sum.py " + code + "然后运行 sum.py然后核对 2550然后保存 sum.txt", 4)
        check(self.read("sum.txt") == "2550")

    def case_lua_records(self):
        self.finish(
            r"创建 orders.csv apple,5\npear,9\napple,3然后读取 orders.csv然后"
            r"Lua local s=0 for n in input:gmatch('apple,(%d+)') do s=s+tonumber(n) end return tostring(s)"
            r"然后核对 8然后保存 fruit.txt",
            5,
        )
        check(self.read("fruit.txt") == "8")

    def case_lua_sandbox(self):
        self.finish(
            "Lua return type(io)..type(os)..type(debug)..type(loadfile)然后核对 nilnilnilnil", 2
        )
        self.fail("Lua while true do end然后创建 escaped.txt x")
        check(not (self.fs / "escaped.txt").exists())

    def case_lua_model_path(self):
        self.finish(
            "代码 lua:local a={3,1,2} table.sort(a) return table.concat(a,',')然后核对 1,2,3", 2
        )

    def case_arithmetic(self):
        self.finish("代码 print((8+7)*2) -> 核对 30 -> 计算 30/4 -> 核对 7.5", 4)

    def case_files(self):
        self.finish(
            "新建 记录.txt 内容为 hello然后追加 记录.txt world然后读取 记录.txt"
            "然后执行 wc -c 记录.txt然后核对 11",
            5,
        )
        check(self.read("记录.txt") == "hello\nworld")

    def case_logs_pipeline(self):
        self.finish(
            r"创建 qa.log ok\nERROR first\nfine\nerror second\nok"
            "然后执行 tail -n 4 qa.log | grep -i error | wc -l然后核对 2"
            "然后执行 cat qa.log | grep ERROR | head -n 1然后核对 ERROR first",
            5,
        )

    def case_commands(self):
        self.finish("终端 uname -a\n执行 uptime\n执行 date -u\n执行 free -m\n执行 df -h", 5)

    def case_metrics(self):
        self.finish("系统状态然后保存 metrics.json", 2)
        data = json.loads(self.read("metrics.json"))
        check(all(int(data[k]) >= 0 for k in ("available_mib", "disk_free_mib", "uptime_s")))
        check(bool(data["time"]))

    def case_metadata(self):
        jid = self.enqueue("创建 private.txt local-only-sentinel然后读取 private.txt")
        self.invoke(jid, "done")
        other = self.enqueue("计算 3+4", sid=2)
        self.invoke(other, "done")
        self.finish("查看执行日志然后保存 report.txt", 2)
        report = self.read("report.txt")
        check(f"#{jid} " in report and "read done" in report and f"#{other} " not in report)
        check("local-only-sentinel" not in report and "private.txt" not in report)
        check(
            not self.query(
                "SELECT 1 FROM events WHERE text LIKE '%local-only-sentinel%'"
            ).fetchone()
        )

    def case_wait(self):
        jid = self.enqueue(
            "创建 delay.txt first然后等待 1然后追加 delay.txt second然后读取 delay.txt"
        )
        started = int(time.time())
        self.invoke(jid, "queued")
        due = self.job(jid)["due"]
        row = self.resume(jid)
        check(
            row["cursor"] == 2
            and row["rounds"] == 1
            and row["question"] == ""
            and len(self.steps(jid)) == 2
        )
        check(started + 1 <= due <= int(time.time()) + 1 and self.read("delay.txt") == "first")
        time.sleep(max(0, due - time.time()) + 0.02)
        self.invoke(jid, "done")
        check(len(self.steps(jid)) == 4 and self.read("delay.txt") == "first\nsecond")

    def case_reply(self):
        jid = self.enqueue("询问 选择颜色然后新建 color.txt $answer然后读取 color.txt然后核对 蓝色")
        self.invoke(jid, "paused")
        row = self.resume(jid)
        check(row["cursor"] == 1 and row["question"] == "选择颜色" and not row["answer"])
        check(not (self.fs / "color.txt").exists())
        self.query("BEGIN IMMEDIATE")
        try:
            changed = self.query(
                "UPDATE agent_resume SET answer='蓝色' WHERE job=? AND sid=1 "
                "AND question<>'' AND answer=''",
                jid,
            ).rowcount
            check(changed == 1)
            changed = self.query(
                "UPDATE jobs SET state='queued',due=? WHERE id=? AND state='paused'",
                int(time.time()),
                jid,
            ).rowcount
            check(changed == 1)
            self.query("COMMIT")
        except Exception:
            self.query("ROLLBACK")
            raise
        self.invoke(jid, "done")
        check(len(self.steps(jid)) == 4 and self.read("color.txt") == "蓝色")

    def case_duplicate(self):
        self.fail("新建 dupe.txt a然后新建 dupe.txt b然后追加 dupe.txt c", 2)
        check(self.read("dupe.txt") == "a")

    def case_mismatch(self):
        self.fail("计算 2+2然后核对 5然后保存 unexpected.txt", 2)
        check(not (self.fs / "unexpected.txt").exists())

    def case_traversal(self):
        self.fail("新建 first.txt x然后读取 ../escape.txt", 0)
        check(not (self.fs / "first.txt").exists())

    def case_hidden(self):
        (self.fs / ".hidden.txt").write_text("synthetic-hidden", encoding="utf8")
        self.fail("读取 .hidden.txt", 0)
        check(".hidden" not in self.finish("列出文件", 1))
        self.fail("执行 cat .hidden.txt")

    def case_links(self):
        original = self.fs.parent / "outside.txt"
        original.write_text("outside", encoding="utf8")
        (self.fs / "sym.txt").symlink_to(original)
        os.link(original, self.fs / "other.txt")
        self.fail("追加 sym.txt disallowed")
        self.fail("执行 cat other.txt")
        check(original.read_text("utf8") == "outside")

    def case_unsupported(self):
        self.fail("新建 marker.txt x然后不支持的操作", 0)
        check(not (self.fs / "marker.txt").exists())
        self.fail("执行 uname -a | sh")
        self.fail("代码 import os")

    def case_budget(self):
        code = r"s=0\nfor i in range(999999): s+=i\nprint(s)"
        self.fail("创建 limit.py " + code + "然后运行 limit.py然后保存 too-big.txt", 2)
        check(not (self.fs / "too-big.txt").exists())

    def case_cancel(self):
        jid = self.enqueue("询问 要继续吗然后创建 forbidden.txt x")
        self.invoke(jid, "paused")
        self.query("UPDATE jobs SET state='cancelled',period=0 WHERE id=? AND state='paused'", jid)
        self.query("DELETE FROM agent_resume WHERE job=?", jid)
        self.invoke(jid, "cancelled", claim=False)
        check(len(self.steps(jid)) == 1 and not (self.fs / "forbidden.txt").exists())

    def case_cancel_at_checkpoint(self):
        # Simulate a scheduler cancellation exactly at a committed checkpoint.
        # A trigger makes this deterministic even on a very fast CPU.
        jid = self.enqueue("新建 checkpoint.txt start然后追加 checkpoint.txt end")
        self.query(f"""CREATE TRIGGER cancel_checkpoint AFTER UPDATE OF cursor ON agent_resume
                    WHEN NEW.job={jid} AND NEW.cursor=1 BEGIN
                    UPDATE jobs SET state='cancelled' WHERE id=NEW.job;
                    DELETE FROM agent_resume WHERE job=NEW.job;
                    END""")
        try:
            self.invoke(jid, "cancelled")
            check(len(self.steps(jid)) == 1 and self.read("checkpoint.txt") == "start")
        finally:
            self.query("DROP TRIGGER cancel_checkpoint")

    def case_stale_dispatch(self):
        jid = self.enqueue("创建 once.txt a然后追加 once.txt b")
        self.invoke(jid, "done")
        self.invoke(jid, "done", claim=False)
        check(len(self.steps(jid)) == 2 and self.read("once.txt") == "a\nb")


def main(exe):
    if os.geteuid() == 0 or not exe.is_file() or not os.access(exe, os.X_OK):
        print(json.dumps({"setup_errors": 1, "root": int(os.geteuid() == 0)}))
        return 2
    os.umask(0o077)
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    with tempfile.TemporaryDirectory(prefix="go-local-") as tmp:
        root = Path(tmp)
        with closing(sqlite3.connect(root / "go.db", isolation_level=None, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            suite = Suite(exe, root, db)
            cases = sorted(k for k in dir(suite) if k.startswith("case_"))
            failures = {}
            for test in cases:
                try:
                    getattr(suite, test)()
                except Exception as exc:
                    failures[test[5:] + "_" + type(exc).__name__] = 1
            elapsed = sorted(suite.times)
            totals = {
                key: db.execute("SELECT count(*) FROM " + key).fetchone()[0]
                for key in ("jobs", "agent_steps", "events")
            }
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if elapsed:
        totals.update(
            median_ms=round(statistics.median(elapsed), 2),
            p95_ms=round(elapsed[math.ceil(0.95 * len(elapsed)) - 1], 2),
            max_ms=round(elapsed[-1], 2),
            total_process_ms=round(sum(elapsed), 2),
        )
    totals.update(
        cases=len(cases),
        passed=len(cases) - len(failures),
        failed=len(failures),
        failures=failures,
        processes=len(elapsed),
        child_maxrss_kib=after.ru_maxrss,
        child_cpu_ms=round(
            (after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime) * 1000, 2
        ),
    )
    print(json.dumps(totals, sort_keys=True))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(strict=True)))
