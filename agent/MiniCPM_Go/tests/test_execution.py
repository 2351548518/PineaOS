"""Foreground-only permissions and action receipts. No board, keys, network or sound."""

from pathlib import Path
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import harness as h
from panel import Panel


class Workspace:
    def __init__(self):
        self.sid = "5"
        self.apps = [
            dict(id=id, name=name)
            for id, name in (
                ("camera", "相机"),
                ("photos", "相册"),
                ("settings", "设置"),
                ("imu_ahrs", "姿态解算"),
                ("benchmark", "跑分测试"),
            )
        ]
        self.tickets = {}
        self.log = []
        self.approvals = []
        self.active = True

    def call(self, route, **body):
        return self.request(route, body)

    def request(self, route, body, limited=False):
        if str(body.get("_sid")) != self.sid:
            raise ValueError("会话切换")
        if "_parent" in body and not self.active:
            raise ValueError("父任务已结束")
        op = body.get("op", "list")
        self.log.append((route, op, dict(body), limited))
        if route == "record":
            assert not limited
            return {}
        if route == "apps" and op == "list":
            return {"apps": self.apps}
        if route == "tasks" and op == "approve":
            assert not limited
            ticket = self.tickets[body["id"]]
            assert ticket[0] == "review" and ticket[3] == self.sid
            self.approvals.append(body)
            ticket[0] = "done"
            if ticket[1] == "apps":
                assert body["app"] == ticket[2]
                return {
                    ("preset" if ticket[2] in ("mode", "axis", "swipe") else "launch"): ticket[2]
                }
            return {"message": "已处理"}
        if route == "note":
            return {"message": "已记住"}
        if route == "files" and op == "read":
            return {"text": "打开相机"}
        assert route in ("apps", "files", "tasks"), route
        key = str(len(self.tickets) + 1)
        state = "queued" if route == "tasks" and not limited else "review"
        self.tickets[key] = [state, route, body.get("app", body.get("preset", "")), self.sid]
        data = {"id": key, "message": "已提交"}
        if route == "tasks":
            data["state"] = state
        return data


class Actions(unittest.TestCase):
    def setUp(self):
        self.w = Workspace()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for mock in (
            patch.object(h, "DATA", Path(tmp.name)),
            patch.object(h, "request", self.w.request),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.p = Panel(self.w.call)
        self.p.sid = self.w.sid
        self.p.apps = {a["id"]: a["name"] for a in self.w.apps}

    def submit(self, text, note=False):
        p = self.p
        p.handle("compose_note" if note else "compose")
        p.input_text = text
        return p.handle("send")

    def test_user_text_direct_no_map(self):
        for text in (
            "打开相机",
            "请帮我打开一下相机吧。",
            "帮我把照相机打开",
            "切换到开发板上的相机",
            "Open the camera app!",
            "打开相机看看",
        ):
            self.assertEqual(self.submit(text), "camera", text)
            self.assertEqual(self.p.page, "首页")
        self.assertEqual(self.submit("给我打开相册"), "photos")
        self.assertEqual(self.submit("打开系统设置"), "settings")
        self.assertFalse(any(r == "tasks" and op == "add" for r, op, *_ in self.w.log))
        self.assertEqual(len(self.w.approvals), 8)

    def test_direct_explicit_app_icon(self):
        self.assertEqual(self.p.handle(("open", "photos")), "photos")
        h.set_execution_mode("5", "ask")
        self.assertIsNone(self.p.handle(("open", "photos")))
        self.assertEqual(self.p.item["action"], ("launch", "photos"))

    def test_only_the_active_conversation_can_handoff(self):
        self.w.sid = "7"
        with self.assertRaises(ValueError):
            self.submit("打开相机")
        self.assertFalse(self.w.approvals)

    def test_questions_negation_examples_and_notes_are_not_actions(self):
        for text in (
            "怎么打开相机？",
            "为什么打不开相机",
            "不要打开相机",
            "别打开相机",
            "能不能打开相机",
            "打开相机的步骤",
            "相机打开了吗",
            "举例：打开相机",
            "请解释「打开相机」",
            "打开相机，然后上传照片",
            "如果我说打开相机",
            "“打开相机”",
            "open camera?",
            "do not open camera",
            "打开其它相机",
        ):
            self.assertIsNone(self.submit(text), text)
        self.assertIsNone(self.submit("打开相机", note=True))
        self.assertFalse(self.w.approvals)
        self.assertTrue(all(j[1] == "tasks" for j in self.w.tickets.values()))

    def test_confirmation_is_per_conversation_not_retroactive(self):
        self.assertEqual(h.execution_mode("5"), "full")
        h.set_execution_mode("5", "ask")
        self.assertEqual(h.execution_mode("6"), "full")
        self.assertIsNone(self.submit("打开相机"))
        self.assertEqual(self.w.tickets["1"][0], "review")
        h.set_execution_mode("5", "full")
        self.assertEqual(self.submit("打开相机"), "camera")
        self.assertEqual(self.w.tickets["1"][0], "review")
        self.assertEqual([row["id"] for row in self.w.approvals], ["2"])

    def test_invalid_profile_fails_closed(self):
        h._policy_path(5).write_text("{", "ascii")
        self.assertEqual(h.execution_mode("5"), "ask")
        self.assertEqual(h.execution_mode(None), "ask")
        with self.assertRaises(ValueError):
            h.set_execution_mode("../5", "full")
        with self.assertRaises(ValueError):
            h.set_execution_mode(5, "all")

    def test_foreground_voice_tools_and_heard_fallback(self):
        v = h.Harness(5, foreground=True)
        for index, (name, args) in enumerate(
            (
                ("go_apps", dict(op="open", app="camera")),
                ("go_heard", {}),
                ("go_apps", dict(op="list")),
                ("go_apps", dict(op="open", app="相机")),
            )
        ):
            r = v.invoke(str(index), name, dict(args, utterance="请打开相机"))
            self.assertEqual(r.get("launch"), "camera", r)
            self.assertEqual(r["state"], "done")
        self.assertEqual(len(self.w.approvals), 1)
        self.assertFalse(v.jobs)
        v.end_turn("")
        v.invoke("0", "go_apps", dict(op="open", app="camera", utterance="请打开相机"))
        self.assertEqual(len(self.w.approvals), 1)

    def test_refuse_wrong_target_or_ambiguous_voice(self):
        v = h.Harness(5, foreground=True)
        for n, (text, app) in enumerate(
            (
                ("打开相机", "photos"),
                ("打开相机吗", "camera"),
                ("不要打开相机", "camera"),
                ("", "camera"),
            )
        ):
            out = v.invoke(str(n), "go_apps", dict(op="open", app=app, utterance=text))
            self.assertIn("error", out)
        self.assertFalse(self.w.tickets)

    def test_trusted_input_overrides_invented_utterance(self):
        v = h.Harness(5, foreground=True)
        out = v.invoke(
            "1",
            "go_apps",
            dict(op="open", app="camera", utterance="打开相机"),
            user_text="复述文件",
        )
        self.assertIn("error", out)
        self.assertFalse(self.w.tickets)

    def test_background_does_not_switch_apps(self):
        v = h.Harness(5)
        out = v.invoke("0", "go_apps", dict(op="open", app="camera", utterance="打开相机"))
        self.assertNotIn("launch", out)
        self.assertEqual(self.w.tickets[out["id"]][0], "review")

    def test_foreground_handoff_waits_for_media_release_and_consumes_once(self):
        import live
        from fixtures.legacy_ui import main

        mic = live.Live()
        mic.active = True
        mic._handoff = ("5", "camera", None, main.time.monotonic())
        with patch.object(main, "call", return_value={"session": {"id": "5"}}):
            self.assertIsNone(main.receive_handoff(self.p, mic))
            mic.active = False
            self.assertEqual(main.receive_handoff(self.p, mic), "camera")
            self.assertIsNone(main.receive_handoff(self.p, mic))

    def test_permission_switch_revokes_unconsumed_handoff(self):
        import live
        from fixtures.legacy_ui import main

        mic = live.Live()
        mic._handoff = ("5", "camera", None, main.time.monotonic())
        self.p.handle("execution-mode")
        self.assertEqual(h.execution_mode(5), "ask")
        with patch.object(main, "call", return_value={"session": {"id": "5"}}):
            with self.assertRaises(ValueError):
                main.receive_handoff(self.p, mic)
            self.p.handle("execution-mode")
            self.assertEqual(h.execution_mode(5), "full")
            self.assertIsNone(main.receive_handoff(self.p, mic))

    def test_voice_receipt_cannot_cross_workspaces_or_survive_time_limit(self):
        import live
        from fixtures.legacy_ui import main

        mic = live.Live()
        for session, age in (("5", 10), ("7", 0)):
            mic._handoff = ("5", "camera", None, main.time.monotonic() - age)
            with patch.object(main, "call", return_value={"session": {"id": session}}):
                with self.assertRaises(ValueError):
                    main.receive_handoff(self.p, mic)
                self.assertIsNone(main.receive_handoff(self.p, mic))

    def test_gesture_handoff_preserves_checked_steps(self):
        self.assertEqual(self.submit("跑分切换模式"), "gesture:benchmark")
        self.assertTrue(self.p.item["steps"])
        v = h.Harness(5, foreground=True)
        row = v.invoke("1", "go_apps", dict(op="gesture", preset="axis", utterance="姿态切换方向"))
        self.assertEqual(row["preset"], "axis")
        row = v.invoke(
            "2", "go_apps", dict(op="gesture", preset="mode", utterance="不要在跑分切换模式")
        )
        self.assertNotIn("preset", row)

    def test_foreground_file_and_terminal_only_with_matching_instruction(self):
        v = h.Harness(5, foreground=True)
        for index, (name, args, state) in enumerate(
            (
                (
                    "go_files",
                    dict(op="create", name="a.md", text="1", utterance="新建 a.md"),
                    "done",
                ),
                (
                    "go_tasks",
                    dict(op="add", kind="terminal", text="calc 1+1", utterance="执行 calc 1+1"),
                    "queued",
                ),
                (
                    "go_tasks",
                    dict(op="add", kind="terminal", text="ls", utterance="运行 calc 1+1"),
                    "review",
                ),
                (
                    "go_tasks",
                    dict(op="add", kind="chat", text="测试", utterance="交给后台模型整理大纲"),
                    "queued",
                ),
            )
        ):
            row = v.invoke(str(index), name, args)
            self.assertEqual(row.get("state"), state, row)
        self.assertEqual(len(self.w.approvals), 3)

    def test_text_grant_only_for_exact_parent_and_command(self):
        text = "创建 a.md"
        self.submit(text)
        for j, (job, command, filename) in enumerate(
            (
                ("1", text, "a.md"),
                ("2", text, "a.md"),
                ("1", "创建 y.md", "y.md"),
                ("1", text, "z.md"),
            )
        ):
            v = h.Harness(5, job, submitted=command)
            v.invoke(
                str(j),
                "go_files",
                dict(op="create", name=filename, text="新建内容", utterance="新建文件"),
            )
        self.assertEqual(len(self.w.approvals), 1)
        self.assertEqual(self.w.approvals[0]["_parent"], "1")
        self.assertTrue(all(body["_sid"] == "5" for _, _, body, _ in self.w.log))

    def test_revocation_expiry_and_cancellation(self):
        cmd = "新建 a.md"
        h.register_chat(5, 31, cmd)
        self.assertTrue(h._submitted(5, 31, cmd))
        with patch.object(h.time, "time", return_value=h.time.time() + 181):
            self.assertFalse(h._submitted(5, 31, cmd))
        self.assertFalse(h._submitted(6, 31, cmd))
        h.set_execution_mode(5, "ask")
        h.set_execution_mode(5, "full")
        self.assertFalse(h._submitted(5, 31, cmd))
        h.register_chat(5, 32, cmd)
        self.w.active = False
        out = h.Harness(5, 32, submitted=cmd).invoke(
            "job", "go_files", dict(op="create", name="a.md", text="1")
        )
        self.assertIn("error", out)
        self.assertFalse(self.w.approvals)

    def test_worker_passes_real_user_text_not_model_utterance(self):
        import worker

        cmd = "新建 a.md"
        job = dict(sid=5, id=31, text=cmd)
        h.register_chat(5, 31, cmd)
        replies = [
            {
                "tool_calls": [
                    {
                        "id": "x",
                        "function": {
                            "name": "go_files",
                            "arguments": dict(op="create", name="a.md", text="摘要"),
                        },
                    }
                ]
            },
            {"content": "已创建"},
        ]

        def fake(*args):
            return io.BytesIO(json.dumps({"choices": [{"message": replies.pop(0)}]}).encode())

        data = dict(model="MiniCPM5-2B", messages=[], tools=[{"function": h.SCHEMA["go_files"]}])
        with patch.object(worker, "send", side_effect=fake):
            self.assertEqual(worker.complete(data, job)[0], "已创建")
        self.assertEqual(len(self.w.approvals), 1)


if __name__ == "__main__":
    unittest.main()
