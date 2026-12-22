"""Offline controller tests. All goal and prompt state uses a temporary private directory."""

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
sys.path.insert(0, str(ROOT / "app"))
import productivity as p
from panel import Panel


if not issubclass(Panel, p.Productivity):

    class WorkPanel(Panel, p.Productivity):
        def content(self):
            if not self.productivity_content():
                return super().content()

        def handle(self, key):
            if not self.productivity_handle(key):
                return super().handle(key)
else:
    WorkPanel = Panel


class Backend:
    def __init__(self):
        self.sid = "1"
        self.jobs = []
        self.files = {}
        self.search_calls = 0
        self.events = [
            {
                "id": "103",
                "sid": "1",
                "name": "日常",
                "kind": "usage",
                "text": "MiniCPM5-1B · 31 tokens",
                "ts": "100",
            },
            {
                "id": "102",
                "sid": "1",
                "name": "日常",
                "kind": "assistant",
                "text": "- 一\n2. 二\n- 一",
                "ts": "100",
            },
            {
                "id": "101",
                "sid": "1",
                "name": "日常",
                "kind": "user",
                "text": "帮我检查板况",
                "ts": "100",
            },
        ]

    def __call__(self, route, **args):
        if args.get("_sid", self.sid) != self.sid:
            raise ValueError("当前会话已切换")
        if route == "home":
            return {"session": {"id": self.sid}}
        if route == "info":
            return {"uptime_s": "11"}
        if route == "history":
            return dict(events=self.events)
        if route == "files":
            assert args["op"] == "create" and args["name"] not in self.files
            self.files[args["name"]] = args["text"]
            return {"message": "OK"}
        if route == "sessions":
            if args.get("op") == "switch":
                self.sid = args["id"]
            if args.get("op") == "new":
                self.sid = "3"
            return dict(
                sessions=[
                    dict(name=n, id=i, active=str(int(self.sid == i)))
                    for n, i in (("日常", "1"), ("排查", "2"), ("技能", "3"))
                ]
            )
        if route == "tasks":
            if args.get("op") == "add":
                job = {
                    **args,
                    "id": str(len(self.jobs) + 1),
                    "output": "",
                    "state": "queued",
                    "due": str(int(time.time()) + args["delay"]),
                    "period": str(args["period"]),
                }
                self.jobs.append(job)
                return {"id": job["id"]}
            if args.get("op") == "get":
                return self.jobs[int(args["id"]) - 1]
            if args.get("op") in ("pause", "resume"):
                self.jobs[int(args["id"]) - 1]["state"] = (
                    "paused" if args["op"] == "pause" else "queued"
                )
                return {}
            return dict(jobs=self.jobs)
        if route == "search":
            self.search_calls += 1
            before = int(args["before"])
            if before > 101:
                return {"matches": [dict(self.events[-1], id=str(164 - i)) for i in range(64)]}
            return {
                "matches": [
                    dict(self.events[-1], id="98", sid="2", name="排查", text="核对  故障 ＬＥＤ")
                ]
            }
        raise AssertionError(route)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = patch.object(p, "STATE", Path(tmp.name))
        state.start()
        self.addCleanup(state.stop)
        self.service = Backend()
        self.ui = WorkPanel(self.service)
        self.ui.sid = self.service.sid
        self.ui.handle(p.HUB)

    def render(self):
        self.assertEqual(self.ui.render().size, (640, 480))
        self.assertNotIn("refresh", [key for _, key in self.ui.actions])
        self.assertGreater(len(self.ui.actions), 2)

    def click(self, name, *args):
        self.render()
        key = p.action(name, *args) if not isinstance(name, tuple) else name
        for (x, y, r, b), k in self.ui.actions:
            if k == key or (k == name and not args):
                return self.ui.tap((x + r) // 2, (y + b) // 2)
        self.fail(f"Missing {name} on page {self.ui.page}")

    def enter(self, text):
        self.render()
        self.ui.input_text = text
        self.ui.handle("send")

    def test_plan(self):
        self.click(p.PLAN)
        self.click("goal")
        self.enter("完成演示")
        self.click("step")
        self.enter("搭建环境")
        self.click("pause")
        with self.assertRaises(ValueError):
            self.click("breakdown")
        self.click("resume")
        self.click("import")
        self.render()
        self.ui.tap(70, 351)
        self.assertEqual(3, p.plan_action("1")["total"])
        self.render()
        self.ui.tap(43, 265)
        self.assertEqual(1, p.plan_action("1")["completed"])
        self.click("export")
        self.assertIn("- [x] 搭建环境", next(iter(self.service.files.values())))
        self.ui.handle("back")
        self.click("breakdown")
        self.assertEqual("输入", self.ui.page)
        self.assertIn("完成演示", self.ui.input_text)
        self.assertFalse(self.service.jobs)
        self.assertEqual(0, p.plan_action("2")["total"])
        with self.assertRaises(ValueError):
            p.plan_action("2", "done", id=1)
        self.assertEqual(0, p.plan_action("1", "reopen", id=1)["completed"])
        self.assertEqual(3, p.plan_action("1", "add", "搭建环境")["total"])

    def test_skill_editor(self):
        self.ui.input_text = "草稿"
        self.click(p.SKILLS)
        self.click("new_prompt")
        self.enter("安检")
        self.enter("帮我分析")
        self.assertEqual(self.ui.input_text, "草稿")
        self.render()
        self.ui.tap(77, 163)
        self.click("edit_prompt")
        self.enter("仔细核对")
        self.click("full")
        self.assertEqual("仔细核对", self.ui.item["body"])
        self.ui.handle("back")
        self.click("use", False)
        self.assertEqual("输入", self.ui.page)
        self.assertIn("仔细核对\n草稿", self.ui.input_text)
        self.assertFalse(self.service.jobs)
        self.ui.handle("back")
        self.ui.handle(p.SKILLS)
        self.click("save_last")
        self.render()
        self.ui.tap(77, 163)
        self.click("remove_prompt")
        self.render()
        self.ui.tap(70, 351)
        self.ui.input_text = ""
        self.render()
        self.ui.tap(77, 163)
        self.click("use", True)
        self.assertEqual(self.ui.sid, "3")
        self.assertFalse(self.service.jobs)
        self.ui.handle("back")
        self.ui.handle(p.SKILLS)
        self.render()
        self.ui.tap(77, 163)
        self.assertNotIn("id", self.ui.item["prompt"])

    def test_find(self):
        self.click(p.SEARCH)
        self.click("query")
        self.enter("led 故障")
        self.assertEqual(2, self.service.search_calls)
        self.assertEqual(1, len(self.ui.item["hits"]))
        self.render()
        self.ui.tap(82, 164)
        self.assertIn("ＬＥＤ", self.ui.item["body"])
        self.assertEqual(self.service.sid, "1")
        self.render()
        self.ui.tap(71, 350)
        self.assertEqual(self.service.sid, "2")
        self.assertEqual("首页", self.ui.page)

    def test_automation(self):
        self.click(p.AUTO)
        self.click("create_task")
        self.click("edit_task")
        self.enter("检查电源")
        self.click("first")
        self.enter("09:30")
        self.click("repeat")
        self.enter("35")
        self.click("review", False)
        self.assertIn("35 分钟", self.ui.item["body"])
        self.assertIn("检查电源", self.ui.item["body"])
        self.assertEqual(self.service.jobs, [])
        self.ui.handle("back")
        self.click("review", False)
        self.render()
        with patch("productivity.time.time", return_value=time.time() + 130):
            with self.assertRaises(ValueError):
                self.ui.tap(71, 350)
        self.assertFalse(self.service.jobs)
        self.ui.handle("back")
        self.click("review", False)
        self.render()
        self.ui.tap(75, 348)
        self.assertEqual(self.service.jobs[0]["period"], "2100")
        self.ui.handle(p.AUTO)
        self.render()
        self.ui.tap(80, 150)
        self.render()
        self.ui.tap(278, 417)
        self.assertEqual(self.service.jobs[0]["state"], "paused")
        self.render()
        self.ui.tap(80, 150)
        self.render()
        self.ui.tap(278, 417)
        self.render()
        self.ui.tap(80, 349)
        self.assertEqual(self.service.jobs[0]["state"], "queued")
        self.render()
        self.ui.tap(80, 150)
        self.render()
        self.ui.tap(533, 419)
        self.click("pick_type")
        self.click("set_kind", "chat")
        self.click("review", True)
        self.assertIn("计费", self.ui.item["body"])
        self.render()
        self.ui.tap(72, 350)
        self.assertEqual(len(self.service.jobs), 2)
        self.assertEqual(self.service.jobs[1]["period"], "0")
        self.assertEqual(self.service.jobs[1]["model"], "MiniCPM5-1B")

    def test_stale_plan(self):
        self.click(p.PLAN)
        self.click("goal")
        self.service.sid = "2"
        with self.assertRaises(ValueError):
            self.enter("应该失败")
        self.assertFalse(p.plan_action("1")["goal"])
        self.assertFalse(p.plan_action("2")["goal"])

    def test_edit_step(self):
        self.click(p.PLAN)
        self.click("step")
        self.enter("第一步")
        self.render()
        self.ui.tap(293, 264)
        self.click("edit_step")
        self.enter("检查网络")
        self.assertEqual(p.plan_action("1")["steps"][0]["text"], "检查网络")
        self.click("remove_step")
        self.render()
        self.assertEqual(p.plan_action("1")["total"], 1)
        self.ui.tap(75, 348)
        self.assertEqual(p.plan_action("1")["total"], 0)

    def test_stats(self):
        self.click("usage")
        self.assertIn("31", self.ui.item["body"])
        self.ui.handle("back")
        self.assertEqual(p.HUB, self.ui.page)

    def test_time(self):
        self.assertEqual(p.parse_time("30", 45), 1845)
        with self.assertRaises(ValueError):
            p.parse_time("24:50", 45)
        with self.assertRaises(ValueError):
            p.parse_time("00:99", 45)
        self.assertEqual(p.interval(604800), "每 7 天")

    @unittest.skipIf(os.name == "nt", "requires symlinks")
    def test_db_symlink(self):
        (p.STATE / "productivity.sqlite3").symlink_to(p.STATE / "other")
        with self.assertRaises(ValueError):
            p.plan_action("1")
        self.assertFalse((p.STATE / "other").exists())


if __name__ == "__main__":
    unittest.main()
