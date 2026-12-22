"""Offline-only agent, queue, persistence and 640x480 navigation tests."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import agents
import agents_device
from agents import Board
from agents_ui import AgentsUI
from panel import Panel


class Service:
    def __init__(self):
        db = self.db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.executescript("""CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,
            model TEXT,state TEXT,period INT,verify INT,output TEXT DEFAULT '');
            CREATE TABLE events(sid INT,kind TEXT,text TEXT,ts INT);""")
        self.timeout = False
        self.fail = False

    def jobs(self):
        return [dict(j) for j in self.db.execute("SELECT * FROM jobs ORDER BY id")]

    def __call__(self, route, _sid=None, op=None, **args):
        if route == "home":
            return {"session": {"id": "1"}}
        assert route == "tasks"
        if op == "add":
            if self.fail:
                raise ValueError("no key")
            assert args["agent"] == "yes"
            with self.db:
                jid = self.db.execute(
                    "INSERT INTO jobs(sid,kind,text,model,state,period,verify) VALUES(?,?,?,?,'queued',0,3)",
                    (_sid, args["kind"], args["text"], args["model"]),
                ).lastrowid
            if self.timeout:
                raise OSError("response lost")
            return {"id": str(jid)}
        if op == "list":
            return {"jobs": [j for j in self.jobs() if str(j["sid"]) == _sid]}
        if op == "get":
            return self.jobs()[args["id"] - 1]
        state = {"cancel": "cancelled", "pause": "paused", "resume": "queued"}[op]
        with self.db:
            self.db.execute(
                "UPDATE jobs SET state=? WHERE id=? AND sid=?", (state, args["id"], _sid)
            )

    def run(self, complete, jid=1):
        with self.db:
            self.db.execute("UPDATE jobs SET state='running' WHERE id=? AND state='queued'", (jid,))
        agents.execute(
            self.db, self.db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone(), complete
        )


class Tests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name)
        path.chmod(0o700)
        p = patch.object(agents, "STATE", path)
        p.start()
        self.addCleanup(p.stop)
        self.s = Service()
        self.addCleanup(self.s.db.close)
        self.b = Board(self.s, 1)
        self.ids = [self.b.create(*r) for r in agents.PRESETS[:3]]
        self.a, self.b2, self.c = self.ids
        self.cid = self.b.plan(self.a, "项目一")
        self.requests = []

    def start(self):
        for a in self.ids:
            self.b.edit(a, enabled=True)

    def reply(self, data):
        self.assertNotIn("tools", data)
        self.assertEqual(data["messages"][0]["role"], "system")
        self.requests.append(json.loads(data["messages"][1]["content"]))
        return "报告" + str(len(self.requests)), 29

    def test_relay_memory_and_inbox_after_restart(self):
        self.start()
        self.b.edit(self.a, memory="记忆只属甲")
        self.b.edit(self.b2, model="MiniCPM5-1B")
        review = self.b.preview(self.cid, self.ids, 300)
        self.assertEqual(self.s.jobs(), [])
        self.b.submit(review)
        self.assertRaises(ValueError, self.b.submit, review)
        self.s.run(self.reply)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.requests[1]["上一位成员来信"]["正文"], "报告1")
        self.assertNotIn("记忆只属甲", str(self.requests[1:]))
        self.assertEqual(self.requests[2]["上一位成员来信"]["正文"], "报告2")
        self.assertIn("报告3", agents.job_summary(self.s.jobs()[0]))
        self.assertEqual({r[0] for r in self.s.db.execute("SELECT kind FROM events")}, {"usage"})
        b = Board(self.s, 1)
        b.sync()
        b.sync()
        self.assertEqual(b.card(self.cid)["state"], "done")
        self.assertEqual(len(b.letters(self.b2)), 1)
        self.assertEqual(len(b.letters(self.c)), 1)
        self.assertEqual(len(b.letters(self.a, True)), 1)
        b.read(self.b2, b.letters(self.b2)[0]["id"])
        self.assertEqual(b.roster()[1]["unread"], 0)
        n = b.plan(self.b2, "下一件事")
        spec = b.preview(n, [self.b2])["data"]["chain"][0]
        self.assertEqual(spec["history"], [["项目一", "报告2"]])
        self.assertEqual(spec["model"], "MiniCPM5-1B")
        b.edit(self.b2, reset=True)
        self.assertEqual(b.preview(n, [self.b2])["data"]["chain"][0]["history"], [])
        self.assertEqual(b.card(self.cid)["parts"][1]["reply"], "报告2")

    def test_no_relay_after_cancel(self):
        self.start()
        self.b.submit(self.b.preview(self.cid, self.ids))

        def stop(data):
            self.b.stop(self.b2)
            return self.reply(data)

        self.s.run(stop)
        self.b.sync()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.b.card(self.cid)["state"], "cancelled")
        self.assertEqual(self.b.letters(self.b2), [])
        self.assertFalse(self.b.roster()[1]["enabled"])

    def test_role_lifecycle(self):
        self.assertRaises(ValueError, self.b.preview, self.cid, self.ids)
        self.start()
        self.b.submit(self.b.preview(self.cid, [self.a]))
        self.b.control(self.cid, "pause")
        self.assertEqual(self.b.roster()[0]["active"], "paused")
        self.assertRaises(ValueError, self.b.edit, self.a, duty="change")
        self.b.control(self.cid, "resume")
        self.b.stop(self.a)
        self.assertEqual(self.b.card(self.cid)["state"], "cancelled")
        self.assertEqual(self.b.roster()[0]["active"], None)

    def test_scoped_mail_and_approval_integrity(self):
        self.start()
        other = Board(self.s, 2)
        a = other.create("另一会话", "测试")
        self.assertRaises(ValueError, self.b.mail, self.a, a, "泄漏")
        self.assertRaises(ValueError, other.card, self.cid)
        self.assertRaises(ValueError, self.b.preview, self.cid, [self.a, self.a])
        self.assertRaises(ValueError, self.b.preview, self.cid, [self.a], -1)
        self.b.mail(self.a, self.b2, "请审阅")
        self.assertEqual(self.b.letters(self.b2)[0]["sender"], "规划师")
        self.assertEqual(other.letters(a), [])
        rev = self.b.preview(self.cid, self.ids)
        self.b.edit(self.b2, duty="新的职责")
        self.assertRaises(ValueError, self.b.submit, rev)
        self.assertEqual(self.s.jobs(), [])

    def test_failure_keeps_earlier_output(self):
        self.start()
        self.b.submit(self.b.preview(self.cid, self.ids))

        def fail(data):
            if self.requests:
                raise TimeoutError()
            return self.reply(data)

        self.s.run(fail)
        self.b.sync()
        c = self.b.card(self.cid)
        self.assertEqual(c["state"], "failed")
        self.assertEqual(c["parts"][0]["reply"], "报告1")
        self.assertEqual(self.b.letters(self.c), [])
        self.assertTrue(c["info"])

    def test_ambiguous_submit_recovers_without_duplicate(self):
        self.start()
        rev = self.b.preview(self.cid, self.ids)
        self.s.fail = True
        self.assertRaises(ValueError, self.b.submit, rev)
        self.assertEqual(self.b.card(self.cid)["state"], "draft")
        self.s.fail = False
        self.s.timeout = True
        self.assertRaises(ValueError, self.b.submit, rev)
        self.assertRaises(ValueError, self.b.submit, rev)
        self.b.sync()
        self.assertEqual(self.b.card(self.cid)["jid"], 1)
        self.assertEqual(len(self.s.jobs()), 1)

    def test_worker_rejects_unknown_parameters(self):
        self.start()
        self.b.submit(self.b.preview(self.cid, self.ids))
        bad = json.loads(self.s.jobs()[0]["text"])
        bad["tools"] = ["shell"]
        with self.s.db:
            self.s.db.execute("UPDATE jobs SET text=?", (json.dumps(bad),))
        self.s.run(self.reply)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.s.jobs()[0]["state"], "failed")

    def test_device_script_both_modes_offline(self):
        case = self

        class API:
            @staticmethod
            def call(route, **args):
                import time

                args.setdefault("_sid", "1")
                result = case.s(route, **args)
                if args.get("op") == "add" and not args["delay"]:
                    case.s.run(case.reply)
                if args.get("op") == "get":
                    result["due"] = str(int(time.time()) + 3600)
                return result

            @staticmethod
            def request(route, body, limited):
                if not limited:
                    raise AssertionError("admin")
                if route == "history":
                    return {"events": []}
                if body["op"] == "add":
                    raise ValueError("denied")
                result = API.call(route, **body)
                for row in result.get("jobs", [result]):
                    row.update(text="智能体任务", output="仅限本机查看")
                return result

        for paid in (False, True):
            with tempfile.TemporaryDirectory() as tmp, patch.object(agents, "STATE", Path(tmp)):
                Path(tmp).chmod(0o700)
                self.s = Service()
                self.addCleanup(self.s.db.close)
                with patch("builtins.print"):
                    agents_device.exercise(API, agents, paid, wait=0)
                self.assertEqual(len(self.requests), 2 if paid else 0)

    def test_ui_approval(self):
        self.start()
        if issubclass(Panel, AgentsUI):
            p = Panel(self.s)
        else:

            class Preview(AgentsUI, Panel):
                def handle(self, key):
                    if not self.agents_handle(key):
                        return super().handle(key)

                def content(self):
                    if not self.agents_content():
                        return super().content()

                def lab_action(self, op, value=None):
                    if op.startswith("agents:"):
                        return self.agents_handle((op, value))
                    return super().lab_action(op, value)

            p = Preview(self.s)

        def show(page):
            self.assertEqual(p.page, page)
            self.assertEqual(p.render().size, (640, 480))
            self.assertNotIn((20, 250, 310, 332), [xy for xy, _ in p.actions])
            for (l, t, r, b), key in p.actions:
                self.assertTrue(0 <= l < r <= 640 and 0 <= t < b <= 480, key)

        p.handle("agents:home")
        show("长期智能体")
        p.tap(128, 89)
        show("角色主页")
        p.tap(123, 204)
        show("键入")
        p.input_text = "协作任务"
        p.handle("send")
        show("执行记录")
        p.tap(448, 287)
        show("接力顺序")
        p.tap(115, 245)
        show("协作成员")
        p.tap(129, 99)
        show("接力顺序")
        p.tap(108, 311)
        show("详情")
        self.assertIn("2 次 MAP", p.item["title"])
        self.assertFalse(self.s.jobs())
        p.tap(181, 358)
        show("执行记录")
        self.assertEqual(len(self.s.jobs()), 1)
        self.s.run(self.reply)
        p.tap(120, 281)
        show("执行记录")
        self.assertEqual(p.item["card"]["state"], "done")
        p.tap(460, 363)
        show("协作成员")
        p.tap(130, 106)
        show("详情")
        p.tap(200, 351)
        show("角色信箱")
        self.assertEqual(len(self.b.letters(self.a)), 1)
        p.handle("back")
        show("角色主页")
        p.tap(468, 346)
        show("身份与记忆")
        p.tap(126, 419)
        show("详情")
        self.assertIn("报告2", p.item["body"])
        self.assertNotIn("报告1", p.item["body"])
        self.assertEqual(len(self.s.jobs()), 1)


if __name__ == "__main__":
    unittest.main()
