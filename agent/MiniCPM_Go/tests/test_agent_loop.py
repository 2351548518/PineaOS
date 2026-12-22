"""Autonomy regression. No device, microphone, user stores, account or network."""

import json
import os
from pathlib import Path
import sys
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
from test_agents import Service, Panel
import agents
import agent_loop as loop


class Queue(Service):
    def __init__(self):
        super().__init__()
        self.db.execute("ALTER TABLE jobs ADD COLUMN ts INT DEFAULT 0")
        self.db.execute("ALTER TABLE jobs ADD COLUMN due INT DEFAULT 0")
        self.source = "合成短文"

    def __call__(self, route, _sid=None, op=None, **args):
        if route == "files":
            assert _sid == "1"
            size = len(self.source.encode())
            if op == "list":
                return {"files": [{"name": "demo.md", "size": size}]}
            if op == "read":
                return {"text": self.source, "size": size}
            raise ValueError("unexpected operation")
        result = super().__call__(route, _sid, op, **args)
        if op == "add":
            with self.db:
                self.db.execute(
                    "UPDATE jobs SET ts=?,due=?",
                    (int(time.time()), int(time.time()) + args["delay"]),
                )
        return result


class Autonomous(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        path = Path(temp.name)
        path.chmod(0o700)
        Path("files").mkdir()
        self.out = Path("files/1")
        p = patch.object(agents, "STATE", path)
        p.start()
        self.addCleanup(p.stop)
        self.api = Queue()
        self.addCleanup(self.api.db.close)
        self.b = agents.Board(self.api, "1")
        self.ids = [self.b.create(*s) for s in agents.PRESETS[:3]]
        for i in self.ids:
            self.b.edit(i, enabled=True)
        self.cid = self.b.plan(self.ids[0], "准备一份供实验室使用的清单。")
        self.reqs = []

    def submit(self, people=1, **kwargs):
        self.b.submit(
            self.b.preview(self.cid, self.ids[:people], auto=dict(loop.options(), **kwargs))
        )

    def turn(self, reply):
        def complete(data):
            self.assertNotIn("tools", data)
            self.reqs.append(json.loads(data["messages"][1]["content"]))
            return reply, 37

        self.api.run(complete)
        return self.api.jobs()[0]

    def test_correction_from_local_observation(self):
        self.submit(2, terms="仪器")
        self.assertEqual(self.turn("清单")["state"], "queued")
        self.assertEqual(self.turn("通过")["state"], "queued")
        self.assertEqual(self.turn("请归还仪器。")["state"], "done")
        self.assertIn("缺少 仪器", self.reqs[2]["本地校验反馈"])
        self.assertEqual(self.reqs[1]["上轮草稿"], "清单")
        self.assertEqual(self.reqs[1]["本次板况"], {})
        b = agents.Board(self.api, "1")
        b.sync()
        result = b.card(self.cid)
        self.assertEqual(result["state"], "done")
        self.assertIn("已调用 3/4 次", result["info"])
        self.assertEqual((self.out / "agent-1-1.md").read_text("utf8"), "请归还仪器。\n")
        self.assertIn(agents.digest("请归还仪器。\n")[:12], result["info"])
        self.assertEqual(len(self.api.jobs()), 1)
        self.assertEqual(len(b.letters(self.ids[1])), 1)

    def test_repeated_resume_without_frontend(self):
        self.submit(schedule=1, rounds=3, status=True)
        self.b = None
        with patch.object(
            loop, "status_sample", side_effect=[{"剩余存储MiB": k} for k in (54, 53, 51)]
        ) as collect:
            for n in (1, 2, 3):
                self.turn("存储情况")
                r = self.turn("通过")
                if n < 3:
                    self.assertEqual(r["state"], "queued")
                    self.assertGreaterEqual(r["due"], int(time.time()) + 59)
                else:
                    self.assertEqual(r["state"], "done")
                self.assertIn("剩余存储MiB", (self.out / f"agent-1-{n}.md").read_text("utf8"))
            self.assertEqual(collect.call_count, 3)
        self.assertEqual(len(self.reqs), 6)
        self.assertEqual(self.reqs[2]["上轮草稿"], "")
        self.assertEqual(self.reqs[-1]["本次板况"], {"剩余存储MiB": 51})
        self.assertEqual(
            self.api.db.execute("SELECT COUNT(*) FROM events WHERE kind='usage'").fetchone()[0], 6
        )

    def test_cancellation_race_before_delivery(self):
        self.submit()
        self.turn("合法草稿")
        self.b.sync()

        def stop(_):
            self.b.stop(self.ids[0])
            return "通过", 45

        self.api.run(stop)
        self.assertEqual(self.api.jobs()[0]["state"], "cancelled")
        self.assertFalse(self.out.exists())

    def test_real_wal_worker_and_queue_use_separate_connections(self):
        self.submit()
        disk = sqlite3.connect("queue.db")
        self.addCleanup(disk.close)
        self.api.db.backup(disk)
        disk.execute("PRAGMA journal_mode=WAL")
        disk.row_factory = sqlite3.Row
        for n in range(2):
            with disk:
                disk.execute("UPDATE jobs SET state='running' WHERE id=1 AND state='queued'")
            process = sqlite3.connect("queue.db", timeout=1)
            try:
                process.row_factory = sqlite3.Row

                def respond(_):
                    if n:
                        # Real queue controller wins the race during the model response.
                        with disk:
                            disk.execute(
                                "UPDATE jobs SET state='cancelled' WHERE id=1 AND state='running'"
                            )
                    return ("通过" if n else "后台结果"), 30

                agents.execute(process, process.execute("SELECT * FROM jobs").fetchone(), respond)
            finally:
                process.close()
            row = disk.execute("SELECT state,output FROM jobs").fetchone()
            self.assertEqual(row[0], "cancelled" if n else "queued")
            self.assertEqual(json.loads(row[1])["checkpoint"]["step"], 1)
        self.assertFalse(self.out.exists())

    def test_pause_revoke_pending_iterations(self):
        self.submit()
        self.turn("草稿")
        self.b.sync()
        self.b.control(self.cid, "pause")
        self.assertEqual(self.turn("不应调用")["state"], "paused")
        self.assertEqual(len(self.reqs), 1)
        self.b.control(self.cid, "resume")
        self.b.control(self.cid, "cancel")
        self.assertEqual(self.turn("不应调用")["state"], "cancelled")
        self.assertEqual(len(self.reqs), 1)

    def test_limit_and_rejection(self):
        self.submit(3, rounds=3, format="json")
        for _ in range(4):
            r = self.turn("注释")
        self.assertEqual(len(self.reqs), 3)
        self.assertEqual(r["state"], "failed")
        self.assertIn("轮数已用尽", agents.job_summary(r))
        self.assertFalse(self.out.exists())

    def test_deadline_covers_queued_and_inflight(self):
        self.submit()
        self.turn("从未落盘")
        with patch.object(loop.time, "time", return_value=time.time() + 3700):
            self.assertEqual(self.turn("通过")["state"], "failed")
        self.assertEqual(len(self.reqs), 1)
        self.assertFalse(self.out.exists())

    def test_anchored_numeric_acceptance(self):
        cfg = dict(loop.options(), terms="样本数=3 最小值=12 最大值=20 平均值=16.00")
        ok = "样本数 3，最小值=12，最大值：20，平均值为 16.00"
        self.assertFalse(loop.verify_text(ok, cfg))
        for bad in (
            ok[6:],
            ok.replace("=12", "=20"),
            ok.replace("16.00", "116.00"),
            ok.replace(" 3", " 13"),
            ok + " 平均值=17",
            ok.replace("：20", "：20.5"),
        ):
            self.assertTrue(loop.verify_text(bad, cfg), bad)
        self.assertFalse(loop.matches("3", "13"))
        self.assertFalse(loop.matches("3", "-3"))
        self.assertTrue(loop.matches("3", "数量 3"))

    def test_only_fixed_source_snapshot(self):
        cfg = dict(loop.options(), source="demo.md")
        rev = self.b.preview(self.cid, self.ids, auto=cfg)
        self.api.source = "已改"
        with self.assertRaises(ValueError):
            self.b.submit(rev)
        self.submit(source="demo.md")
        self.api.source = "不应读取"
        self.turn("起草")
        self.turn("通过")
        self.assertEqual(self.reqs[1]["本次可用材料"], "已改")

    def test_invalid_contracts(self):
        for invalid in (
            {"rounds": 999},
            {"rounds": True},
            {"source": "../demo.md"},
            {"schedule": -1},
            {"terms": "a b c d e f g"},
            {"format": "py"},
            {"status": "yes"},
            {"other": 1},
        ):
            with self.assertRaises(ValueError):
                self.submit(**invalid)
        self.assertEqual(self.api.jobs(), [])

    def test_conflict_does_not_overwrite(self):
        self.submit()
        self.turn("有效任务")
        self.out.mkdir()
        file = self.out / "agent-1-1.md"
        file.write_bytes(b"saved")
        self.assertEqual(self.turn("通过")["state"], "failed")
        self.assertEqual(file.read_bytes(), b"saved")

    def test_csv_and_json(self):
        csv = dict(loop.options(), format="csv")
        for txt in ("a,b", "a,b\n1\n2", "a,b\n=4,2", "a,b\n1,+x"):
            self.assertTrue(loop.verify_text(txt, csv))
        self.assertFalse(loop.verify_text('a,b\n"one,two",-2.1', csv))
        for txt in ("{}", '{"k":NaN}', '{"a":1,"a":2}', '"hello"'):
            self.assertTrue(loop.verify_text(txt, dict(csv, format="json")))
        self.submit(format="json")
        self.turn("错误回复")
        self.turn('~~~')
        self.assertEqual(self.turn('{"尺寸":28}')["state"], "done")
        self.assertEqual(json.loads((self.out / "agent-1-1.json").read_bytes()), {"尺寸": 28})

    def message_panel(self, kind="assistant"):
        p = Panel(self.api)
        p.sid = "1"
        p.handle(("event", dict(kind=kind, id="100", text="整理读书会通知")))
        p.render()
        p.tap(530, 353)
        self.assertEqual(p.page, "消息操作")
        p.render()
        p.tap(461, 385)
        self.assertEqual(p.page, "协作成员")
        p.render()
        p.tap(138, 189)
        self.assertEqual(p.page, "详情")
        p.render()
        return p

    def test_chat_message_to_role_is_a_draft(self):
        p = self.message_panel("voice")
        self.assertEqual(len(self.b.cards()), 1)
        self.assertIn("整理读书会通知", p.item["body"])
        p.tap(151, 347)
        self.assertEqual(p.page, "执行记录")
        card = p.item["card"]
        self.assertEqual(card["owner"], self.ids[1])
        self.assertEqual(card["state"], "draft")
        self.assertEqual(card["body"], "整理读书会通知")
        p.render()
        p.tap(424, 284)
        p.render()
        p.tap(120, 431)
        self.assertEqual(p.page, "自主交付")
        self.assertFalse(self.api.jobs())

    def test_message_cancel_and_session_change_do_not_create_plans(self):
        p = self.message_panel()
        p.handle("back")
        self.assertEqual(p.page, "协作成员")
        p.handle("back")
        self.assertEqual(p.page, "消息操作")
        p.item["body"] = "大" * 2001
        with self.assertRaisesRegex(ValueError, "2000"):
            p.handle("agents:message")
        p = self.message_panel()
        p.sid = "2"
        with self.assertRaisesRegex(ValueError, "重新选择"):
            p.handle("agents:save-message")
        self.assertEqual(len(self.b.cards()), 1)
        self.assertFalse(self.api.jobs())

    def test_640x480(self):
        p = Panel(self.api)

        def draw(name):
            self.assertEqual(p.page, name)
            self.assertEqual(p.render().size, (640, 480))
            self.assertNotIn((20, 250, 310, 332), [xy for xy, _ in p.actions])
            for (x, y, x2, y2), _ in p.actions:
                self.assertTrue(0 <= x < x2 <= 640 and 0 <= y < y2 <= 480)

        p.handle(("agents:card", self.cid))
        draw("执行记录")
        p.tap(440, 277)
        draw("接力顺序")
        p.tap(450, 434)
        draw("自主交付")
        p.tap(425, 270)
        draw("选择材料")
        p.tap(150, 111)
        draw("自主交付")
        p.tap(237, 276)
        p.input_text = "仪器"
        p.handle("send")
        draw("自主交付")
        p.tap(199, 207)
        draw("自主交付")
        p.tap(456, 436)
        draw("详情")
        self.assertIn("合成短文", p.item["body"])
        self.assertIn("12 次 MAP", p.item["title"])
        self.assertEqual(self.api.jobs(), [])
        with self.assertRaises(ValueError):
            p.handle("agents:submit")
        for _ in range(30):
            if "agents:submit" in dict(p.actions).values():
                break
            p.tap(156, 349)
            draw("详情")
            self.assertEqual(self.api.jobs(), [])
        self.assertIn("agents:submit", dict(p.actions).values())
        p.tap(156, 349)
        draw("执行记录")
        self.assertEqual(len(self.api.jobs()), 1)


if __name__ == "__main__":
    unittest.main()
