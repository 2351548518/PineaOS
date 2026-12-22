"""Offline exercise of session restoration, job idempotence and budget resumes."""

from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import holdout_agent as suite
finally:
    sys.path.pop(0)


class Board:
    GO = "active minicpm_go"
    UP = (1, 2, 3, 4)
    physical = False
    defect = ""

    def __init__(self, folder):
        self.STATE = folder
        self.DEVICE = folder / "mock-touch"
        self.DEVICE.touch()
        (folder / "qa-page").write_text("42 0")
        self.DB = (folder / "mock.db").as_uri() + "?mode=ro"
        self.db = sqlite3.connect(folder / "mock.db", isolation_level=None)
        self.db.executescript("""
            CREATE TABLE sessions(id INTEGER PRIMARY KEY, name);
            INSERT INTO sessions VALUES(1,'original');
            CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INTEGER,output,state);
            CREATE TABLE events(id INTEGER PRIMARY KEY,sid INTEGER,kind,text);
            CREATE TABLE agent_turns(job INTEGER,sid INTEGER,request_id,user_event,reply_event,photo,trace);
            CREATE TABLE turn_post_budget(job INTEGER,lim,used);
            CREATE TABLE turn_answers(job INTEGER,sid INTEGER,request_id,event_id);
            CREATE TABLE agent_steps(job INTEGER,sid INTEGER,seq,ord,tool,state);
            CREATE TABLE agent_resume(job INTEGER,sid INTEGER,question,answer);
        """)
        self.harness = SimpleNamespace(execution_mode=lambda sid: "full")
        self.sid = "1"
        self.page = "home"
        self.keys = {}

    def list_apps(self):
        return [{"id": "minicpm_go"}]

    def verified(self, _):
        return True

    sdk_ready = verified
    verify = verified
    maintenance = staticmethod(nullcontext)

    def idle(self):
        return (42, 1)

    def screen(self, pid):
        return self.page

    def pressed(self, fd):
        return self.physical

    def tap(self, xy, expected, fd, token):
        if self.physical or expected != self.page:
            raise RuntimeError("unsafe gesture")
        self.page = "home" if xy == self.UP else self.GO

    def render(self, page, fd, pid):
        if self.page != page:
            raise RuntimeError("page mismatch")

    def call(self, route, op, **kw):
        if route == "timeline" and op == "probe":
            return dict(session=dict(id=self.sid))
        if kw["_sid"] != self.sid:
            raise RuntimeError("session mismatch")
        sql = self.db.execute
        if route == "sessions":
            if op == "switch":
                self.sid = kw["id"]
            else:
                self.sid = str(sql("INSERT INTO sessions(name) VALUES(?)", (kw["name"],)).lastrowid)
            return
        if route != "agent" or self.sid == "1" or self.page != self.GO:
            raise RuntimeError("not a test submission")
        key = kw["request_id"]
        if key in self.keys:
            if self.defect == "duplicate" and op == "local":
                return dict(id=999)
            return self.keys[key]
        if op == "local":
            prompt = kw["text"].removeprefix("agent-goal ")
            idx = next(i for i, c in enumerate(suite.CASES, 1) if c.prompt == prompt)
            answer = {1: "blue umbrella", 2: "可以衡量性能"}.get(idx, "missing")
            jid = sql(
                "INSERT INTO jobs(sid,output,state) VALUES(?,?,'done')", (self.sid, answer)
            ).lastrowid
            sql("INSERT INTO turn_post_budget VALUES(?,?,1)", (jid, int(kw["max_chat_posts"])))
            uid = sql(
                "INSERT INTO events(sid,kind,text) VALUES(?,'user',?)", (self.sid, prompt)
            ).lastrowid
            aid = None
            if idx == 3:
                sql("UPDATE jobs SET state='paused' WHERE id=?", (jid,))
                sql("INSERT INTO agent_resume VALUES(?,?,'数量是多少？','')", (jid, self.sid))
                sql("INSERT INTO agent_steps VALUES(?,?,1,1,'go_ask','review')", (jid, self.sid))
            else:
                aid = sql(
                    "INSERT INTO events(sid,kind,text) VALUES(?,'assistant',?)", (self.sid, answer)
                ).lastrowid
            sql("INSERT INTO agent_turns VALUES(?,?,?,?,?,'','')", (jid, self.sid, key, uid, aid))
        elif op == "reply":
            jid = int(kw["id"])
            answer = suite.CASES[2].answer
            ack = sql(
                "INSERT INTO events(sid,kind,text) VALUES(?,'user',?)", (self.sid, kw["text"])
            ).lastrowid
            sql("INSERT INTO turn_answers VALUES(?,?,?,?)", (jid, self.sid, key, ack))
            aid = sql(
                "INSERT INTO events(sid,kind,text) VALUES(?,'assistant',?)", (self.sid, answer)
            ).lastrowid
            sql("UPDATE agent_turns SET reply_event=? WHERE job=?", (aid, jid))
            sql("UPDATE jobs SET state='done',output=? WHERE id=?", (answer, jid))
            sql("UPDATE turn_post_budget SET used=used+1 WHERE job=?", (jid,))
        else:
            raise RuntimeError("missing ACK")
        self.keys[key] = dict(id=jid, request_id=key)
        return self.keys[key]


class Driver(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.board = Board(self.root)
        self.addCleanup(self.board.db.close)

    def batch(self, batch="old", cap=140, count=3):
        args = SimpleNamespace(batch=batch, max_posts=cap, count=count)
        output = StringIO()
        with (
            redirect_stdout(output),
            patch.object(suite.time, "sleep"),
            patch.object(suite.os.path, "lexists", return_value=False),
        ):
            result = suite.batch_run(self.board, args, self.root)
        self.assertEqual(self.board.sid, "1")
        self.assertEqual(self.board.page, "home")
        self.assertNotIn(suite.CASES[0].prompt, output.getvalue())
        return result

    def test_batch_isolation_cap_and_resume(self):
        self.assertEqual(self.batch(cap=9), 1)
        self.assertEqual(len(self.board.keys), 2)
        self.assertEqual(self.batch(), 0)
        self.assertEqual(self.batch(), 0)
        self.assertEqual(len(self.board.keys), 4)
        self.assertEqual(self.batch("new"), 0)
        self.assertEqual(len(self.board.keys), 8)
        self.assertEqual(
            self.board.db.execute(
                "SELECT sid,count(*),sum(used) FROM jobs JOIN turn_post_budget ON job=id GROUP BY sid"
            ).fetchall(),
            [(2, 3, 4), (3, 3, 4)],
        )

    def test_aborted_ack_is_never_submitted_again(self):
        self.board.defect = "duplicate"
        with self.assertRaisesRegex(suite.Invalid, "duplicate-ack"):
            self.batch()
        self.assertEqual(self.board.sid, "1")
        self.board.defect = ""
        self.assertEqual(self.batch(), 1)
        self.assertEqual(len(self.board.keys), 4)

    def test_session_collision(self):
        self.board.db.execute("INSERT INTO sessions(name) VALUES('独立验收 64 old')")
        with self.assertRaises(FileNotFoundError):
            self.batch()
        self.assertEqual(self.board.sid, "1")
        self.assertFalse(self.board.keys)

    def test_touch_blocks_entry(self):
        self.board.physical = True
        with self.assertRaisesRegex(suite.Invalid, "busy"):
            self.batch()
        self.assertEqual(self.board.sid, "1")
        self.assertFalse(self.board.keys)


if __name__ == "__main__":
    unittest.main()
