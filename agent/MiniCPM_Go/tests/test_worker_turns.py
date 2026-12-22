"""Offline model/tool fixtures. No service connection, physical I/O or MAP credentials."""

import io
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worker


def call(cid, tool="go_info", **args):
    return {
        "id": cid,
        "type": "function",
        "function": {"name": tool, "arguments": json.dumps(args)},
    }


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
        CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,model TEXT,state TEXT,
                          due INT,period INT,output TEXT DEFAULT '',ts INT,verify INT DEFAULT 0);
        CREATE TABLE events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT);
        INSERT INTO jobs VALUES (54,3,'chat','请写入测试笔记','MiniCPM5-2B','running',0,0,'',10,0);
        INSERT INTO jobs VALUES (55,3,'chat','请写入测试笔记','MiniCPM5-2B','running',0,0,'',11,0);
        """)
        self.job = dict(db.execute("SELECT * FROM jobs WHERE id=54").fetchone(), _journal=db)
        self.sent = []
        self.replies = []

        def send(_, body):
            embedded = json.loads(json.dumps(body))
            self.assertNotIn("deadline", embedded)
            self.assertNotIn("_journal", embedded)
            self.sent.append(embedded)
            item = self.replies.pop(0)
            msg = {"tool_calls": item} if isinstance(item, list) else {"content": item}
            return io.BytesIO(
                json.dumps({"choices": [{"message": msg}], "usage": {"total_tokens": 3}}).encode()
            )

        for target, fake in (("send", send), ("Harness", None)):
            handle = (
                patch.object(worker, target) if fake is None else patch.object(worker, target, fake)
            )
            stub = handle.start()
            self.addCleanup(handle.stop)
            if target == "Harness":
                self.handle = stub.return_value.invoke
        self.handle.return_value = {"message": "已完成"}

    def run_turn(self, *replies):
        self.replies = list(replies)
        data = worker.request_body(self.db, self.job)
        return worker.complete(data, self.job)

    def rows(self):
        return [
            dict(r)
            for r in self.db.execute("SELECT * FROM tool_receipts ORDER BY turn,step,ordinal")
        ]

    def test_five_steps_then_answer_and_ordered_call_ids(self):
        result = self.run_turn(*[[call(str(i))] for i in range(5)], "完成")
        self.assertEqual(result, ("完成", 18))
        self.assertEqual(
            [(r["turn"], r["step"], r["ordinal"], r["call_id"]) for r in self.rows()],
            [(54, i + 1, 1, str(i)) for i in range(5)],
        )
        self.assertEqual(self.handle.call_count, 5)
        self.assertNotIn("go_sequence", {t["function"]["name"] for t in self.sent[0]["tools"]})

    def test_worker_passes_live_database_and_publishes_user_and_result(self):
        self.replies = [[call("op", "go_note", text="memo")], "已记录"]
        with (
            patch.object(worker.sqlite3, "connect", return_value=self.db),
            patch.object(worker, "Path"),
        ):
            worker.execute(54)
        self.assertEqual(
            [tuple(r) for r in self.db.execute("SELECT state,output FROM jobs WHERE id=54")],
            [("done", "已记录")],
        )
        self.assertEqual(self.rows()[0]["turn"], 54)
        self.assertEqual(
            [r[0] for r in self.db.execute("SELECT kind FROM events WHERE sid=3 ORDER BY id")],
            ["user", "assistant", "usage"],
        )

    def test_stop_at_time_budget(self):
        with patch.object(worker, "TURN_SECONDS", 0):
            with self.assertRaisesRegex(worker.TurnStop, "时间上限"):
                self.run_turn([call("never", "go_note", text="never")])
        self.handle.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_call_budget_is_per_turn(self):
        with patch.object(worker, "MAX_CALLS", 3):
            self.run_turn([call("a"), call("b")], [call("c")], "完成")
        self.assertNotIn("tools", self.sent[-1])
        self.assertEqual(self.handle.call_count, 3)

    def test_excluded_tool_cannot_be_called(self):
        with self.assertRaises(worker.TurnStop):
            self.run_turn([call("bad", "go_sequence", utterance="动作")], "完成")
        self.handle.assert_not_called()
        self.assertEqual(self.rows()[0]["state"], "failed")

    def test_write_receipt_commits_before_io_and_no_replay(self):
        def write(*unused):
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.rows()[-1]["state"], "running")
            return {"id": "33", "state": "done", "message": "private result"}

        self.handle.side_effect = write

        def note(cid):
            return call(cid, "go_note", text="private input", utterance=cid)

        self.run_turn([note("a")], [note("b")], "记好了")
        self.assertEqual(self.handle.call_count, 1)
        self.assertEqual([r["state"] for r in self.rows()], ["done", "reused"])
        self.assertNotIn("private", json.dumps(self.rows()))
        self.assertEqual(json.loads(self.rows()[0]["receipt"])["id"], "33")
        with self.assertRaisesRegex(worker.TurnStop, "未自动重放"):
            self.run_turn([note("a")])
        self.assertEqual(self.handle.call_count, 1)
        self.job["id"] = 55
        self.run_turn([note("a")], "记好了")
        self.assertEqual(self.handle.call_count, 2)

    def test_unknown_write_never_retries(self):
        self.handle.side_effect = TimeoutError()
        with self.assertRaises(worker.TurnStop):
            self.run_turn([call("a", "go_note", text="hello"), call("b")])
        self.assertEqual([r["state"] for r in self.rows()], ["unknown", "skipped"])
        self.assertEqual(self.handle.call_count, 1)

    def test_interrupted_after_dispatch_does_not_replay(self):
        self.handle.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_turn([call("write", "go_note", text="hello")])
        self.assertEqual(self.rows()[0]["state"], "running")
        with self.assertRaises(worker.TurnStop):
            self.run_turn([call("other", "go_note", text="hello")])
        self.assertEqual(self.handle.call_count, 1)

    def test_failed_read_stops_batch_then_next_step_can_recover(self):
        self.handle.side_effect = [{"error": "read failed"}, {"available_mib": "200"}]
        self.run_turn([call("a"), call("b", "go_note", text="never")], [call("c")], "200")
        self.assertEqual([r["state"] for r in self.rows()], ["failed", "skipped", "done"])
        records = self.sent[1]["messages"][-2:]
        self.assertEqual([r["tool_call_id"] for r in records], ["a", "b"])
        self.assertTrue(all("error" in json.loads(r["content"]) for r in records))
        self.assertEqual(self.handle.call_count, 2)

    def test_failed_read_is_not_model_certified(self):
        self.handle.return_value = {"error": "read failed"}
        with self.assertRaises(worker.TurnStop):
            self.run_turn([call("a")], "已完成")

    def test_legacy_ticket_stays_pending_without_further_writes(self):
        self.handle.return_value = {"id": "181", "message": "ticket"}
        result, tokens = self.run_turn(
            [call("a", "go_apps", op="open", app="camera"), call("b", "go_note", text="never")],
            "已经开好了",
        )
        self.assertIn("#181 等待确认", result)
        self.assertEqual(tokens, 3)
        self.assertEqual([r["state"] for r in self.rows()], ["review", "skipped"])

    def test_inspecting_child_state_is_a_read(self):
        self.handle.return_value = {"state": "failed", "id": "181"}
        self.assertEqual(
            self.run_turn([call("q", "go_tasks", op="get", id=181)], "失败")[0], "失败"
        )
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_cancel_mid_batch(self):
        def cancel(*unused):
            with self.db:
                self.db.execute("UPDATE jobs SET state='cancelled' WHERE id=54")
            return {"message": "ok"}

        self.handle.side_effect = cancel
        with self.assertRaisesRegex(worker.TurnStop, "任务已停止"):
            self.run_turn([call("q"), call("mutate", "go_note", text="no")])
        self.assertEqual(self.handle.call_count, 1)

    def test_output_remains_valid_json(self):
        self.handle.return_value = {"text": '大段文字😀"\\\n' * 2500}
        self.run_turn([call("read", "go_files", op="read", name="a")], "完成")
        encoded = self.sent[1]["messages"][-1]["content"]
        self.assertLessEqual(len(encoded), 3000)
        self.assertTrue(json.loads(encoded)["truncated"])

    def test_budget_keeps_final_summary_request(self):
        self.run_turn(*[[call(str(i))] for i in range(worker.MAX_STEPS)], "汇总")
        self.assertNotIn("tools", self.sent[-1])
        self.assertEqual(self.handle.call_count, worker.MAX_STEPS)
        self.assertIn("tools", self.sent[-2])

    def test_duplicate_ids_rejected_before_first_write(self):
        with self.assertRaises(worker.TurnStop):
            self.run_turn(
                [call("same", "go_note", text="one"), call("same", "go_note", text="two")]
            )
        self.handle.assert_not_called()


if __name__ == "__main__":
    unittest.main()
