"""Offline adapter regression against the id/string shapes of native/actions.hpp."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import agent_context as ctx
import agent_store
import background
import gestures
import harness
import operator_scope
import productivity54 as planner
import workspace54 as ws


class MockAgent:
    def __init__(self):
        self.sid = "1"
        self.sessions = [dict(id="1", name="我的会话"), dict(id="2", name="second session")]
        self.stream = []
        self.files = {"readme.md": "示例\n第一条", "MEMORY.md": "我的笔记"}
        self.events = [
            dict(id="4", kind="usage", text="MiniCPM5-2B · 640 tokens", ts="100"),
            dict(id="3", kind="assistant", text="- 排查\n2. 验证", ts="100"),
            dict(id="2", kind="user", text="/new 不执行", ts="98"),
        ]
        self.jobs = {
            "5": dict(
                id="5",
                kind="app",
                text="camera",
                state="review",
                output="",
                verify="0",
                period="0",
                due="100",
                sid="1",
                name="我的会话",
            )
        }

    def __call__(self, route, **kwargs):
        self.stream.append((route, kwargs))
        if kwargs.pop("_sid") != self.sid:
            raise ValueError("会话已切换")
        op = kwargs.pop("op", "list")
        if route == "history":
            return {"events": [r for r in self.events if kwargs.get("query", "") in r["text"]]}
        if route == "sessions":
            if op == "rename":
                self.sessions[0]["name"] = kwargs["name"]
            elif op in ("new", "fork"):
                self.sid = str(len(self.sessions) + 1)
                self.sessions.insert(0, dict(id=self.sid, name=kwargs["name"]))
            elif op == "switch":
                self.sid = kwargs["id"]
            return dict(sessions=self.sessions)
        if route == "search":
            return dict(
                matches=[
                    dict(r, sid="1", name="我的会话")
                    for r in self.events
                    if int(r["id"]) < kwargs["before"]
                ]
            )
        if route == "files":
            name = kwargs.get("name", "")
            if op == "list":
                return dict(
                    files=[
                        dict(name=n, size=str(len(s.encode())))
                        for n, s in self.files.items()
                        if name in n
                    ]
                )
            if op == "search":
                return dict(
                    matches=[
                        dict(name=n, match=body)
                        for n, body in self.files.items()
                        if kwargs["text"] in body
                    ]
                )
            if op == "read":
                return dict(text=self.files[name], size=str(len(self.files[name].encode())))
            if op == "save":
                assert kwargs["original"] == self.files[name]
                self.files[name] = kwargs["text"]
            elif op == "create":
                assert name not in self.files
                self.files[name] = kwargs["text"]
            elif op == "archive":
                self.files.pop(name)
            elif op == "rename":
                self.files[kwargs["to"]] = self.files.pop(name)
            else:
                raise AssertionError(op)
            return {}
        if route == "tasks":
            if op == "list":
                return dict(jobs=list(self.jobs.values()))
            if op == "add":
                return dict(id="6")
            job = self.jobs[kwargs["id"]]
            if op == "get":
                return dict(job)
            if op == "approve":
                assert kwargs["app"] == job["text"]
                job["state"] = "done"
                return {"preset" if job["kind"] == "gesture" else "launch": job["text"]}
            if op in ("pause", "resume", "cancel"):
                job["state"] = {"pause": "paused", "resume": "queued", "cancel": "cancelled"}[op]
                return dict(message="ok")
        if route == "apps":
            return dict(apps=[dict(id="camera", name="相机"), dict(id="benchmark", name="跑分")])
        if route == "background":
            return dict(jobs=list(self.jobs.values()), recent=[], memory_kb=100)
        if route == "info":
            return dict(available_mib="100", total_mib="400", disk_free_mib="4096", uptime_s=3700)
        if route == "agent":
            if op == "reply":
                self.jobs[kwargs["id"]]["state"] = "queued"
            return dict(id="6", text="日志")
        if route == "timeline":
            return dict(key="yes")
        if route == "note":
            return {}
        raise AssertionError((route, op))


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for module, name in (
            (planner, "STATE"),
            (ctx, "DATA"),
            (ctx, "UI"),
            (harness, "DATA"),
            (background, "UI"),
        ):
            p = patch.object(module, name, self.root)
            p.start()
            self.addCleanup(p.stop)
        self.api = MockAgent()

    def request(self, op, arg="", text="", confirmed=False):
        out = ws.handle("1", op, arg, text, confirmed, self.api)
        self.assertLessEqual(len(out.get("body", "").encode()), 24000)
        self.assertLessEqual(len(out.get("rows", [])), 100)
        if out.get("direct"):
            self.assertEqual(len(out["rows"]), 1)
            self.assertFalse(out.get("body"))
            self.assertTrue(out["rows"][0].get("input") or out["rows"][0].get("confirm"))
        for row in out.get("rows", []):
            self.assertIn(
                row["op"], {*ws._HANDLERS, "ws.more", "home", "compose", "exit", "tasks", "tools"}
            )
            self.assertTrue(row["label"])
            self.assertLessEqual(len(row.get("arg", "").encode()), 4096)
        return out

    @staticmethod
    def row(view, op):
        return next(r for r in view["rows"] if r["op"] == op)

    def push(self, view, op, value="", approved=True):
        row = self.row(view, op)
        return self.request(op, row.get("arg", ""), value, approved and bool(row.get("confirm")))

    def compact(self, view):
        for row in view["rows"]:
            self.assertLessEqual(len(row["label"]), 12)
            self.assertLessEqual(len(row.get("hint", "")), 16)

    def test_conversations_recent_first_and_no_name_dialog(self):
        for op, prefix in [("ws.new", "会话 "), ("ws.fork", "分支 ")]:
            with self.subTest(op=op):
                self.api = MockAgent()
                self.api.sessions[0]["name"] = "很长的当前会话名" * 3
                self.api.sessions += [
                    dict(id="3", name="会话 1221-101919"),
                    dict(id="4", name="其他"),
                ]
                view = self.request("ws.sessions")
                self.assertEqual(
                    [r["op"] for r in view["rows"][:4]],
                    ["ws.new", "ws.rename", "ws.switch", "ws.switch"],
                )
                self.compact(view)
                self.assertEqual(
                    self.row(view, "ws.rename")["prefill"], self.api.sessions[0]["name"]
                )
                self.assertNotIn("input", self.row(view, op))
                self.assertFalse(self.row(view, op).get("confirm"))
                self.assertEqual(self.push(view, op), dict(home=True))
                self.assertTrue(self.api.sessions[0]["name"].startswith(prefix))

    def test_benign_rename_and_save_return_to_destination(self):
        view = self.request("ws.sessions")
        self.assertFalse(self.row(view, "ws.rename").get("confirm"))
        changed = self.push(view, "ws.rename", "新名称")
        self.assertEqual(changed["refresh"], "ws.sessions")
        self.assertEqual(self.row(changed, "ws.rename")["prefill"], "新名称")
        self.assertTrue(changed["notice"])
        note = self.push(self.request("ws.records"), "ws.note", "本地笔记")
        self.assertEqual(note["refresh"], "ws.records")
        self.assertTrue(note["notice"])
        self.assertEqual(sum(route == "note" for route, _ in self.api.stream), 1)
        self.request(note["refresh"])
        self.assertEqual(sum(route == "note" for route, _ in self.api.stream), 1)
        saved = self.push(self.request("ws.file", "readme.md"), "ws.save", "修改后的正文")
        self.assertEqual(saved["refresh"], "ws.file")
        self.assertEqual(saved["body"], "修改后的正文")
        self.assertTrue(saved["notice"])
        with self.assertRaises(ValueError):
            self.push(saved, "ws.archive", approved=False)
        removed = self.push(saved, "ws.archive")
        self.assertTrue(removed["notice"])
        self.assertEqual(removed["refresh"], "ws.files")
        self.assertNotIn("readme.md", [r.get("arg") for r in removed["rows"]])

    def test_task_board_is_compact_and_session_private(self):
        self.api.jobs["5"]["text"] = "长任务描述" * 10
        self.api.jobs["7"] = dict(
            self.api.jobs["5"], id="7", sid="2", name="长会话名称" * 8, text="其他会话的私人任务"
        )
        view = self.request("ws.background")
        self.compact(view)
        self.assertNotIn("其他会话的私人任务", json.dumps(view, ensure_ascii=False))
        self.assertEqual(self.row(view, "ws.switch")["arg"], "2")
        self.assertEqual(self.row(view, "ws.task")["arg"], "5")
        for op in ("ws.sessions", "ws.metrics", "ws.background", "ws.automation", "ws.quick"):
            for row in self.request(op)["rows"]:
                self.assertNotIn(row["label"], ["刷新", "刷新进度", "回到对话", "首页"])
                self.assertNotEqual(row["op"], "home")
        quick = self.request("ws.quick")
        self.assertFalse(self.row(quick, "ws.quick_add").get("confirm"))
        notice = self.push(quick, "ws.quick_add")
        self.assertTrue(notice["home"])
        self.assertIn("#6", notice["notice"])
        with self.assertRaises(ValueError):
            self.request("ws.quick_add", "export")
        with self.assertRaises(ValueError):
            self.push(quick, "ws.pc", approved=False)

    def test_screen_short_list_has_full_one_time_disclosure(self):
        target = dict(
            name="一个安装在本机的名称特别长的测试程序",
            sensor="相机",
            notice="提示" * 20,
            entry="main.py",
            meta=[1],
        )
        pinned = dict(target, target="detector", sha256="456")
        with (
            patch.object(operator_scope, "catalog", return_value={"detector": target}),
            patch.object(operator_scope, "pin", return_value=pinned),
        ):
            view = self.request("ws.screen")
            self.compact(view)
            self.assertEqual(view["rows"][0]["op"], "ws.screen_goal")
            self.assertIn("ws.gestures", [r["op"] for r in view["rows"]])
            self.assertIn("ws.receipt", [r["op"] for r in view["rows"]])
            grant = self.push(view, "ws.screen_goal", "查看结果")
            self.assertTrue(grant["direct"])
            disclosure = self.row(grant, "ws.screen_run")["confirm"]
            for text in (target["name"], "查看结果", "镜头", "5 张画面", "MAP", "计费"):
                self.assertIn(text, disclosure)
            with self.assertRaises(ValueError):
                self.push(grant, "ws.screen_run", approved=False)

    def test_short_forms_and_explicit_hardware_approval(self):
        first = self.request("ws.filename", text="topic.txt")
        self.assertTrue(first["direct"])
        self.assertTrue(self.row(first, "ws.create")["confirm"])
        form = self.request("ws.template_title", text="可复用")
        self.assertTrue(form["direct"])
        saved = self.push(form, "ws.add_template", "一条本地模板")
        self.assertEqual(saved["refresh"], "ws.favorites")
        self.assertTrue(saved["notice"])
        self.assertEqual(self.request("ws.templates")["refresh"], "ws.templates")
        draft = self.push(self.request("ws.load_path", "benchmark"), "ws.draw", "58,448")
        gesture = self.push(draft, "ws.save_path")
        self.assertEqual(gesture["refresh"], "ws.load_path")
        self.assertEqual(gesture["refresh_arg"], "benchmark")
        self.assertTrue(gesture["notice"])
        self.assertTrue(self.row(gesture, "ws.run_path")["confirm"])
        self.assertNotIn("ws.load_path", [r["op"] for r in gesture["rows"]])
        with self.assertRaises(ValueError):
            self.push(gesture, "ws.run_path", approved=False)
        schedule = self.request("ws.schedule", "chat")
        schedule = self.push(schedule, "ws.schedule_body", "总结当前会话")
        grant = self.push(schedule, "ws.review_schedule")
        self.assertTrue(grant["direct"])
        self.assertIn("计费", self.row(grant, "ws.authorize")["confirm"])
        self.assertIn("总结当前会话", self.row(grant, "ws.authorize")["confirm"])
        with self.assertRaises(ValueError):
            self.push(grant, "ws.authorize", approved=False)

    def test_no_success_notice_on_failure(self):
        with patch.object(self, "api", return_value={"error": "拒绝写入"}):
            for op, arg, text in (
                ("ws.note", "", "test"),
                ("ws.quick_add", "status", ""),
                ("ws.create", "bad.txt", "data"),
            ):
                with self.subTest(op=op), self.assertRaises(ValueError):
                    self.request(op, arg, text, True)
        self.assertFalse(self.request("ws.files").get("notice"))

    def test_root_actions(self):
        for op in (
            "sessions files records search memory skills goals automation favorites permissions "
            "quick usage metrics log background screen gestures apps receipt templates"
        ).split():
            with self.subTest(op=op):
                self.assertIn("title", self.request("ws." + op))
        with self.assertRaises(ValueError):
            self.request("ws.__dict__")
        with self.assertRaises(ValueError):
            ws.handle("2", "ws.files", "", "", False, self.api)

    def test_switch_search_records(self):
        results = self.request("ws.search", text="验证 排查")
        self.assertIn("排查", self.push(results, "ws.hit")["body"])
        event = self.push(self.request("ws.records", text="不执行"), "ws.record")
        self.assertIn("/new", self.row(event, "compose")["arg"])
        self.push(event, "ws.save_record", "report.md")
        self.assertEqual(self.api.files["report.md"], "/new 不执行")
        self.assertIn("640 tokens", self.request("ws.usage")["body"])
        self.assertEqual(self.api.sid, "1")
        self.assertEqual(self.push(self.request("ws.sessions"), "ws.switch"), dict(home=True))
        self.assertEqual(self.api.sid, "2")

    def test_files_and_concurrent_write(self):
        draft = self.request("ws.filename", text="新建.txt")
        with self.assertRaises(ValueError):
            self.push(draft, "ws.create", "a", False)
        created = self.push(draft, "ws.create", "a")
        changed = self.push(created, "ws.append", "b")
        self.assertEqual(changed["body"], "a\nb")
        with self.assertRaises(ValueError):
            self.push(created, "ws.save", "回滚")
        next_view = self.push(changed, "ws.rename_file", "fresh.md")
        self.assertEqual(self.api.files["fresh.md"], "a\nb")
        self.push(next_view, "ws.archive")
        self.assertNotIn("fresh.md", self.api.files)
        with self.assertRaises(ValueError):
            self.request("ws.filename", text="../outside.txt")

    def test_pagination_and_no_replay(self):
        self.api.files["long.txt"] = "中文" * 7900
        doc = self.request("ws.file", "long.txt")
        second = self.push(doc, "ws.more")
        self.assertEqual(doc["body"] + second["body"], self.api.files["long.txt"])
        self.assertEqual(second["refresh"], "ws.more")
        self.assertEqual(self.request(second["refresh"], second["refresh_arg"]), second)
        self.api.files["long.txt"] += "追加"
        with self.assertRaises(ValueError):
            self.push(doc, "ws.more")
        self.api.files.update({f"item{n}.txt": "内容" for n in range(115)})
        files = self.request("ws.files")
        final = self.push(files, "ws.more")
        all_rows = files["rows"] + final["rows"]
        self.assertEqual(len([r for r in all_rows if r["op"] == "ws.file"]), len(self.api.files))
        with self.assertRaises(ValueError):
            self.request("ws.more", json.dumps(["ws.quick_add", "export", 1, "x"]), confirmed=True)

    def test_large_search_keeps_results_after_session_matches(self):
        self.api.sessions = [dict(id=str(i), name="验证 " + str(i)) for i in range(1, 101)]
        first = self.request("ws.search", text="验证")
        tail = self.push(first, "ws.more")
        self.assertEqual(self.row(tail, "ws.hit")["arg"], "3")
        self.assertEqual(self.request(tail["refresh"], tail["refresh_arg"]), tail)

    def test_permissions_and_local_command(self):
        page = self.request("ws.permissions")
        self.push(page, "ws.set_permission")
        self.assertEqual(harness.execution_mode("1"), "ask")
        confirmed = self.request("ws.command", text="读取 readme.md")
        self.assertEqual(self.push(confirmed, "ws.ack")["body"], "1. 读取 readme.md\n示例\n第一条")
        with self.assertRaises(ValueError):
            self.push(confirmed, "ws.ack", approved=False)
        self.assertFalse(any(k == "tasks" for k, p in self.api.stream))

    def test_goals_and_prompts(self):
        plan = self.request("ws.goals")
        goal = self.push(plan, "ws.goal", "可靠性检查")
        self.assertIn("可靠性检查", self.row(goal, "compose")["arg"])
        preview = self.push(goal, "ws.import_steps")
        merged = self.push(preview, "ws.merge_steps")
        item = self.push(merged, "ws.step")
        done = self.push(item, "ws.toggle_step")
        self.assertIn("1/2", done["body"])
        with self.assertRaises(ValueError):
            self.push(item, "ws.remove_step")
        self.push(done, "ws.export_goal")
        self.assertTrue(any("- [x]" in s for s in self.api.files.values()))
        recent = self.push(self.request("ws.favorites"), "ws.save_last")
        doc = self.push(recent, "ws.template")
        self.assertEqual(self.row(doc, "compose")["arg"], "/new 不执行")
        self.push(doc, "ws.edit_template", "新模板")
        with self.assertRaises(ValueError):
            self.push(doc, "ws.remove_template")
        self.assertEqual(planner.plan_action("2")["total"], 0)

    def test_task_scope_and_confirm(self):
        view = self.request("ws.task", "5")
        with self.assertRaises(ValueError):
            self.push(view, "ws.approve", approved=False)
        self.api.jobs["5"]["text"] = "benchmark"
        with self.assertRaises(ValueError):
            self.push(view, "ws.approve")
        fresh = self.request("ws.task", "5")
        self.assertEqual(self.push(fresh, "ws.approve"), dict(launch="benchmark"))
        with self.assertRaises(ValueError):
            self.push(fresh, "ws.approve")
        self.api.jobs["5"].update(kind="chat", state="queued", model="MiniCPM5-1B", text="task")
        paused = self.push(self.request("ws.task", "5"), "ws.pause")
        active = self.push(paused, "ws.resume")
        self.push(active, "ws.cancel")
        self.assertEqual(self.api.jobs["5"]["state"], "cancelled")

    def test_automation(self):
        flow = self.push(self.request("ws.automation"), "ws.schedule")
        flow = self.push(flow, "ws.schedule_body", "喝水")
        flow = self.push(flow, "ws.first", "12")
        flow = self.push(flow, "ws.repeat", "60")
        ready = self.push(flow, "ws.review_schedule")
        with self.assertRaises(ValueError):
            self.push(ready, "ws.authorize", approved=False)
        with patch.object(ws.time, "time", return_value=9000000000):
            with self.assertRaises(ValueError):
                self.push(ready, "ws.authorize")
        self.push(ready, "ws.authorize")
        params = self.api.stream[-1][1]
        self.assertIn(params["delay"], (719, 720))
        self.assertEqual(
            (params["kind"], params["text"], params["period"]), ("reminder", "喝水", 3600)
        )

    def test_memory_visibility(self):
        mem = self.request("ws.command", text="/memory")
        mem = self.push(mem, "ws.add_memory", "喜欢简洁答复")
        self.assertEqual(ctx.context("1"), "")
        row = self.push(mem, "ws.memory_item")
        with self.assertRaises(ValueError):
            self.push(row, "ws.share", approved=False)
        shared = self.push(row, "ws.share")
        self.assertIn("喜欢简洁", ctx.context("1"))
        self.push(self.push(shared, "ws.memory_item"), "ws.unshare")
        self.assertEqual(ctx.context("1"), "")
        local = self.request("ws.import_memory", "MEMORY.md", confirmed=True)
        self.assertTrue(any(r["label"] == "我的笔记" for r in local["rows"]))
        self.assertEqual(ctx.context("1"), "")
        self.assertFalse(any(k == "tasks" for k, p in self.api.stream))

    def test_skill_import_and_dispatch(self):
        self.api.files["SKILL.md"] = (
            "---\nname: report\ndescription: Build a brief\n---\nA simple test."
        )
        imported = self.push(self.request("ws.skills"), "ws.import_skill")
        self.assertTrue(
            any(r["arg"] == "report" for r in imported["rows"] if r["op"] == "ws.skill")
        )
        self.assertFalse(agent_store.public(self.root, "1", "skills")["items"])
        private = self.request("ws.skill", "report")
        self.push(private, "ws.enable")
        self.assertIn("report", agent_store.public(self.root, "1", "skills")["items"])
        preview = self.request("ws.command", text="/report draft")
        self.assertNotIn("tasks", [k for k, p in self.api.stream])
        self.push(preview, "ws.send_skill")
        command = self.api.stream[-1][1]["text"]
        self.assertTrue(command.startswith("/report draft\n#skill:"))
        self.assertNotIn("A simple test", command)

    def test_gestures_and_ai_grant(self):
        with patch.object(background, "start_gesture") as launch:
            path = self.request("ws.load_path", "benchmark")
            path = self.push(path, "ws.draw", "58,448")
            with self.assertRaises(ValueError):
                self.push(path, "ws.run_path", approved=False)
            self.assertFalse(launch.called)
            self.assertEqual(self.push(path, "ws.run_path"), dict(launch="benchmark"))
            self.assertEqual(launch.call_args.args[:2], ("benchmark", [[58, 448]]))
            launch.reset_mock()
            item = dict(name="跑分", sensor="无", notice="", entry="main.py", meta=[0])
            scope = dict(**item, target="benchmark", sha256="a")
            with (
                patch.object(operator_scope, "catalog", return_value={"benchmark": item}),
                patch.object(operator_scope, "pin", return_value=scope),
            ):
                selected = self.request("ws.screen")
                grant = self.push(selected, "ws.screen_goal", "切换模式")
                self.assertFalse(launch.called)
                with self.assertRaises(ValueError):
                    self.push(grant, "ws.screen_run", approved=False)
                scope["sha256"] = "b"
                with self.assertRaises(ValueError):
                    self.push(grant, "ws.screen_run")
                self.assertFalse(launch.called)
                scope["sha256"] = "a"
                self.assertEqual(self.push(grant, "ws.screen_run"), dict(launch="benchmark"))
                self.assertEqual(launch.call_args.args[3], scope)


if __name__ == "__main__":
    unittest.main()
