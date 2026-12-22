"""Offline A/B and malformed data tests. No microphone, hardware, network or real key."""

import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]
import extensions as ex
import team_worker


class FakeService:
    def __init__(self):
        self.files = {}
        self.jobs = []
        self.events = []

    def __call__(self, route, **args):
        sid = args.pop("_sid")
        if route == "history":
            return {"events": self.events}
        if route == "tasks":
            self.jobs.append(dict(args, sid=sid))
            return {"id": str(len(self.jobs)), "state": "queued"}
        assert route == "files"
        op = args["op"]
        if op == "list":
            return {"files": [{"name": name} for s, name in self.files if s == sid]}
        key = (sid, args["name"])
        if op == "create":
            if key in self.files:
                raise ValueError("exists")
            self.files[key] = args["text"]
            return {}
        assert op == "read"
        text = self.files[key]
        return {"text": text, "size": str(len(text.encode()))}


class FakeResponse:
    def __init__(self, data, status=200):
        self.data = data
        self.length = len(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def getheader(self, k, default):
        return default

    def read1(self, size):
        chunk = self.data[:size]
        self.data = self.data[size:]
        self.length -= len(chunk)
        return chunk


class Fixture(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        state = Path(root.name)
        state.chmod(0o700)
        tmp = patch.object(ex, "STATE", state)
        tmp.start()
        self.addCleanup(tmp.stop)
        self.s = FakeService()
        self.x = ex.Library(self.s, 1)


class Offline(Fixture):
    def test_catalog_scope_and_explicit_disable(self):
        self.assertEqual(len(self.x.catalog()), 8)
        custom = self.x.create("检查单", "逐条拆解", "pipeline", ["先写", "再改", "验证"])
        self.x.enable("write", False)
        with self.assertRaises(ValueError):
            self.x.run("write", "hello")
        y = ex.Library(self.s, 2)
        self.assertEqual(len(y.catalog()), 8)
        self.assertEqual(y.run("write", "hello")["state"], "queued")
        with self.assertRaises(ValueError):
            y.run(custom["id"], "hello")
        with self.assertRaises(ValueError):
            self.x.remove("write")
        self.x.remove(custom["id"])
        self.assertEqual(len(self.x.catalog()), 8)

    def test_profile_is_portable_and_disabled_on_import(self):
        name = self.x.export("decision")
        self.assertTrue(name.endswith(".dshgo.json"))
        packet = json.loads(self.s.files["1", name])
        packed, check = packet["code"].split(".")
        payload = zlib.decompress(base64.urlsafe_b64decode(packed + "=="), -15)
        self.assertEqual(
            check, base64.urlsafe_b64encode(hashlib.sha256(payload).digest()[:6]).decode()
        )
        body = json.loads(payload)
        self.assertEqual((body["v"], body["kind"]), (1, "profile"))
        self.assertTrue(body["skills"][0]["files"]["SKILL.md"].startswith("---\nname: pineacam-"))
        self.assertEqual(self.x.sources(), [name])
        card = self.x.preview(name)[0]
        actual = self.x.import_file(name, digest=card["digest"])
        self.assertEqual(actual["mode"], "parallel")
        with self.assertRaises(ValueError):
            self.x.run(actual["id"], "启动")
        self.x.enable(actual["id"], True)
        self.x.run(actual["id"], "比较")
        self.assertEqual(self.s.jobs[-1]["extension"], "yes")
        with self.assertRaises(ValueError):
            self.x.import_file(name)

    def test_raw_profile_and_bare_code(self):
        body = dict(
            kind="profile",
            v=1,
            skills=[dict(name="board", files={"SKILL.md": "根据材料复盘"})],
            settings={"danger": {"status": "ignore"}},
            plugins=[{"spec": "not-installed"}],
        )
        encoded = json.loads(ex.envelope(body))["code"]
        self.assertEqual(ex.preview_text(encoded)[0]["instruction"], "根据材料复盘")
        self.assertEqual(ex.preview_text("说明", "demo.md")[0]["name"], "demo")
        body["skills"][0]["files"]["malicious.py"] = "unused"
        with self.assertRaises(ValueError):
            ex.preview_text(ex.envelope(body))

    def test_invalid_foreign_content(self):
        compressed = zlib.compress(b"x" * (ex.MAX_INFLATE + 1))[2:-4]
        valid = json.loads(ex.envelope(dict(v=1, kind="profile", agentsMd="演示")))["code"]
        for raw in (
            valid[:-2] + "ZZ",
            ex._b64(compressed) + ".aaaaaaaa",
            '{"v":1,"kind":"plugin","plugin":{"source":"npm"}}',
            '{"v":1,"kind":"pineacam","name":"test","exec":"python"}',
            '{"schema":1,"schema":1,"prompts":[]}',
            '{"schema":1,"prompts":[{"title":"a","prompt":3}]}',
            '{"schema":1,"prompts":[{"title":"a","prompt":"\\u0000"}]}',
            '{"dshgo":1,"code":"url"}',
            "https://wrong.invalid/file",
        ):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                ex.preview_text(raw)
        with self.assertRaises(ValueError):
            self.x.preview("../map.key")
        with self.assertRaises(ValueError):
            self.x.create("test", "x", "pipeline", ["a", "a"])
        with self.assertRaises(ValueError):
            self.x.create("test", "hello", "exec")

    def test_community_no_side_effects_and_tamper_guard(self):
        cards = self.x.community()
        self.assertGreaterEqual(len(cards), 6)
        self.assertEqual(self.x.import_community(cards[0]["digest"])["enabled"], False)
        self.s.files["1", "set.json"] = ex.COMMUNITY.read_text("utf8")
        items = self.x.preview("set.json")
        self.s.files["1", "set.json"] = json.dumps(
            {"schema": 1, "prompts": [{"title": "安全检查", "prompt": "另一个任务"}]}
        )
        with self.assertRaises(ValueError):
            self.x.import_file("set.json", 0, items[0]["digest"])
        self.assertEqual(self.s.jobs, [])

    def test_manual_feed_refresh_only_fixed_sources(self):
        body = {
            "schema": 1,
            "prompts": [{"title": "例子", "prompt": "译成英文"}],
            "plugins": [{"name": "unused"}],
            "groups": [{"url": "https://invalid.example"}],
        }
        with patch("http.client.HTTPSConnection") as connect:
            conn = connect.return_value
            self.x.community()
            connect.assert_not_called()
            conn.getresponse.side_effect = [
                FakeResponse(b"", 404),
                FakeResponse(json.dumps(body).encode()),
            ]
            self.assertEqual(self.x.refresh_community(), 1)
            for call in connect.call_args_list:
                self.assertEqual(call.args, ("raw.githubusercontent.com",))
                self.assertGreater(call.kwargs["timeout"], 0)
            for call in conn.request.call_args_list:
                self.assertEqual(call.args[0], "GET")
                self.assertTrue(call.args[1].startswith("/ccch1mneyyy/dsh-go/main/"))
                self.assertEqual(set(call.kwargs["headers"]), {"Accept", "Accept-Encoding"})
            for resp in [
                FakeResponse(b"", 302),
                FakeResponse(b"x" * (ex.MAX_FEED + 1)),
                FakeResponse(b"{}"),
            ]:
                conn.getresponse.side_effect = [resp]
                with self.assertRaises(ValueError):
                    self.x.refresh_community()
                self.assertEqual(self.x.community()[-1]["name"], "例子")
            self.assertEqual(self.s.jobs, [])

    def test_secondary_feed_is_fixed_and_read_only(self):
        body = json.dumps(
            {"schema": 1, "prompts": [{"title": "简化", "prompt": "写得短一些"}]}
        ).encode()
        with patch("http.client.HTTPSConnection") as connect:
            conn = connect.return_value
            conn.getresponse.side_effect = [
                ConnectionResetError(),
                FakeResponse(b"", 404),
                FakeResponse(body),
            ]
            self.assertEqual(self.x.refresh_community(), 1)
            self.assertEqual(connect.call_args.args, ("cdn.jsdelivr.net",))
            self.assertEqual(
                conn.request.call_args.args[1],
                "/gh/ccch1mneyyy/dsh-go@main/app/assets/community/community.json",
            )

    def test_conversation_only_replays_sanitized_text(self):
        self.s.events = [
            dict(kind="usage", text="private", ts="6"),
            dict(kind="tool", text="tool-data", ts="5"),
            dict(kind="assistant", text="OK", ts="4"),
            dict(kind="note", text="no-note", ts="3"),
            dict(
                kind="user",
                text="测试 token=abcdef123456 Bearer abcdefghijklmnop /home/user/a",
                ts="1",
            ),
        ]
        preview = self.x.chat_preview()
        name = self.x.share_chat(preview)
        raw = ex.decode_code(json.loads(self.s.files["1", name])["code"])
        self.assertEqual(raw["v"], 2)
        self.assertEqual([e["type"] for e in raw["entries"]], ["turn", "user", "reply"])
        self.assertEqual(raw["entries"][-1]["t"], 3000)
        item = self.x.import_file(name)
        self.assertEqual(self.s.files["1", item["file"]], preview)
        for part in (
            "private",
            "tool-data",
            "no-note",
            "abcdef123456",
            "abcdefghijklmnop",
            "/home/user",
        ):
            self.assertNotIn(part, preview)
        self.s.events[2]["text"] = "new answer"
        with self.assertRaises(ValueError):
            self.x.share_chat(preview)
        self.assertEqual(self.s.jobs, [])

    def test_reject_credentials_in_skill(self):
        item = self.x.create("example", "Token=ABCDEF01234567")
        with self.assertRaises(ValueError):
            self.x.export(item["id"])


class Team(Fixture):
    def setUp(self):
        super().setUp()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE jobs(id INTEGER PRIMARY KEY, sid INT, kind TEXT, model TEXT, text TEXT,
                            state TEXT, period INT, verify INT, output TEXT);
          CREATE TABLE events(sid INT,kind TEXT,text TEXT,ts INT);
          INSERT INTO events VALUES(1,'assistant','历史不应进入扩展',0);
        """)

    def queue(self, uid):
        self.x.run(uid, "检查输入")
        p = self.s.jobs[-1]
        with self.db:
            self.db.execute(
                "INSERT INTO jobs VALUES(1,1,'chat',?,?,'running',0,2,'')", (p["model"], p["text"])
            )
        return self.job()

    def job(self):
        return self.db.execute("SELECT * FROM jobs WHERE id=1").fetchone()

    def test_parallel_then_review_and_summary(self):
        gate = threading.Barrier(2, timeout=3)
        requests = []

        def complete(data):
            self.assertNotIn("tools", data)
            self.assertEqual(data["chat_template_kwargs"], {"enable_thinking": False})
            self.assertNotIn("历史不应进入扩展", json.dumps(data, ensure_ascii=False))
            requests.append(data)
            user = json.loads(data["messages"][1]["content"])
            if "当前角色" in user:
                self.assertEqual(user["前序成果"], {})
                gate.wait()
                return user["当前角色"] + "的意见", 7
            if "复核意见" in user:
                self.assertEqual(len(user["成员成果"]), 2)
                self.assertEqual(user["复核意见"], "需要核对")
                return "最终答复", 6
            if "成员成果" in user:
                return "需要核对", 3
            return "先分工", 2

        team_worker.execute(self.db, self.queue("decision"), complete)
        task = self.job()
        self.assertEqual(task["state"], "done")
        self.assertIn("成本评估师的意见", task["output"])
        self.assertTrue(task["output"].startswith("最终答复"))
        self.assertEqual(
            [r["model"] for r in requests],
            ["MiniCPM5-2B", "MiniCPM5-1B", "MiniCPM5-1B", "MiniCPM5-2B", "MiniCPM5-2B"],
        )
        events = [(row["kind"], row["text"]) for row in self.db.execute("SELECT * FROM events")]
        self.assertIn(("assistant", "最终答复"), events)
        self.assertIn(("usage", "MiniCPM5-1B · 14 tokens"), events)
        self.assertIn(("usage", "MiniCPM5-2B · 11 tokens"), events)

    def test_ordered_three_member_pipeline(self):
        spec = self.x.create("逐步修正", "解析日志", "pipeline", ["初审", "修正", "核实"])
        stages = []

        def complete(data):
            user = json.loads(data["messages"][1]["content"])
            if "当前角色" in user:
                self.assertEqual(user["前序成果"], {r: r + "完成" for r in stages})
                stages.append(user["当前角色"])
                return stages[-1] + "完成", 1
            return "报告", 2

        team_worker.execute(self.db, self.queue(spec["id"]), complete)
        self.assertEqual(stages, ["初审", "修正", "核实"])
        self.assertEqual(self.job()["state"], "done")

    def test_member_typography(self):
        self.assertEqual(
            team_worker._reply(lambda req: ("文　字\\u200b".replace("\\u200b", chr(8203)), 3), {}),
            ("文 字", 3),
        )
        with self.assertRaises(ValueError):
            team_worker._reply(lambda req: ("ok" + chr(0), 3), {})

    def test_cancel_does_not_publish_final_answer(self):
        done = []

        def complete(data):
            done.append(data["model"])
            self.db.execute("UPDATE jobs SET state='cancelled'")
            return "不应保存", 999

        team_worker.execute(self.db, self.queue("fix"), complete)
        self.assertEqual(len(done), 1)
        self.assertEqual(self.job()["state"], "cancelled")
        self.assertFalse(self.db.execute("SELECT * FROM events WHERE text='不应保存'").fetchall())

    def test_failure_is_bounded_and_preserves_completed_stage(self):
        def complete(data):
            if data["model"] == "MiniCPM5-2B":
                return "已规划", 3
            raise OSError("secret text")

        team_worker.execute(self.db, self.queue("fix"), complete)
        self.assertEqual(self.job()["state"], "failed")
        self.assertIn("已规划", self.job()["output"])
        self.assertNotIn("secret text", self.job()["output"])

    def test_worker_queue_dispatch_no_tools(self):
        import worker

        self.queue("translate")
        with (
            patch.object(worker.sqlite3, "connect", return_value=self.db),
            patch.object(
                worker, "complete", return_value=("<think>private</think>回答", 9)
            ) as complete,
        ):
            worker.execute(1)
            self.assertEqual(complete.call_count, 1)
            (req,) = complete.call_args.args
            self.assertNotIn("tools", req)
            self.assertEqual(req["model"], "MiniCPM5-1B")
        self.assertEqual(self.job()["output"], "回答")

    def test_no_arbitrary_params_or_external_endpoint(self):
        task = dict(self.queue("translate"))
        payload = json.loads(task["text"])
        payload.update(url="https://evil.invalid", command="not permitted")
        task["text"] = json.dumps(payload)
        team_worker.execute(self.db, task, lambda data: self.fail("invalid job must not run"))
        self.assertEqual(self.job()["state"], "failed")


if __name__ == "__main__":
    unittest.main()
