"""Touch entry and permission tests for the native job paths. No device IO."""

import unittest
from unittest.mock import patch
import harness
import panel


class NativeComposer(unittest.TestCase):
    def setUp(self):
        self.sent = []

        def call(route, **fields):
            self.sent.append((route, fields))
            if fields.get("op") == "get":
                return dict(
                    id="37",
                    text="询问 颜色",
                    kind="chat",
                    due="1",
                    model="Local",
                    output="颜色\n请在聊天框输入「继续任务 37 你的回答」",
                    verify="4",
                    state="paused",
                )
            if fields.get("op") == "log":
                return {"text": "#37 ask"}
            return {"id": "37", "native": "yes"}

        self.p = panel.Panel(call)
        self.p.sid = "3"
        self.mode = patch.object(harness, "execution_mode", return_value="full")
        self.access = self.mode.start()
        self.addCleanup(self.mode.stop)

    def send(self, text):
        self.p.handle("compose")
        self.p.input_text = text
        return self.p.handle("send")

    def test_keyboard_no_templates(self):
        p = self.p
        p.handle("compose")
        p.render()
        keys = [key for _, key in p.actions]
        self.assertIn("send", keys)
        self.assertIn("compose_note", keys)
        self.assertTrue(any(isinstance(k, tuple) and k[0] == "type" for k in keys))
        self.assertFalse(any("example" in str(key) for key in keys))
        self.assertFalse(hasattr(p, "linked_plan"))
        self.assertIsNone(p.tap(120, 142))
        self.assertEqual(p.input_text, "")

    def test_confirm(self):
        p = self.p
        self.access.return_value = "ask"
        p.submit_chat("本机任务 计算 5+6")
        self.assertEqual(p.page, "详情")
        self.assertFalse(self.sent)
        with self.assertRaises(ValueError):
            p._dispatch("confirm-native")
        p.render()
        p._dispatch("confirm-native")
        self.assertEqual(self.sent, [("agent", dict(op="local", text="计算 5+6", _sid="3"))])

    def test_reply(self):
        p = self.p
        p._dispatch(("job", dict(id="37")))
        self.assertEqual(p.item["alt"], "回答")
        p._dispatch(p.item["alt_action"])
        self.assertEqual(p.input_text, "继续任务 37 ")
        p.input_text += "light blue"
        p.handle("send")
        self.assertEqual(
            self.sent[-1], ("agent", dict(op="reply", id="37", text="light blue", _sid="3"))
        )

    def test_logs_and_agent(self):
        p = self.p
        p.submit_chat("查看执行日志")
        self.assertEqual(p.item["body"], "#37 ask")
        p.submit_chat("原生助手 用代码计算 71+7")
        self.assertEqual(self.sent[-1], ("agent", dict(op="ask", text="用代码计算 71+7", _sid="3")))

    def test_free_text_routing(self):
        with (
            patch("workspace_run.parse", side_effect=AssertionError("legacy parse")),
            patch("harness.direct_app", side_effect=AssertionError("legacy app")),
        ):
            for text, home in (
                ("给我讲个笑话", False),
                ("读取 red7.jpg 和 digit.pcm，判断数字是否一致", False),
                ("打开设置读取亮度然后去跑分切换模式", True),
                (
                    "写程序算出1到20的偶数和，把结果保存到 sum.txt 再用终端读取，根据结果去设置或跑分",
                    True,
                ),
                ("创建 result.txt 然后用终端读取，查看桌面", True),
                ("创建 test.py 并编程生成文件，随后读屏", True),
                ("读取 digit.pcm blue2.jpg 的内容，再摸一下宠物", True),
                ("根据图片结果写入 answer.txt", False),
                ("怎么设置屏幕亮度？", False),
                ("创建文件，内容为“打开设置”", False),
                ("多模型联动 模型调度", False),
                ("联动示例 本地代码", False),
            ):
                with self.subTest(text=text):
                    self.sent.clear()
                    self.assertEqual(self.send(text), "home-os" if home else None)
                    self.assertEqual(
                        self.sent,
                        [("agent", dict(op="local", text="agent-goal " + text, _sid="3"))],
                    )

    def test_ask_goal_immutable(self):
        self.access.return_value = "ask"
        p = self.p
        text = "请根据计算结果去跑分切换模式"
        self.assertIsNone(self.send(text))
        self.assertFalse(self.sent)
        self.assertEqual((p.page, p.item["body"]), ("详情", text))
        with self.assertRaises(ValueError):
            p.handle("confirm-native")
        p.render()
        self.access.return_value = "full"
        with self.assertRaises(ValueError):
            p.handle("confirm-native")
        self.access.return_value = "ask"
        original = p.item["body"]
        p.item["body"] = "打开设置"
        with self.assertRaises(ValueError):
            p.handle("confirm-native")
        p.item["body"] = original
        p.sid = "7"
        with self.assertRaises(ValueError):
            p.handle("confirm-native")
        p.sid = "3"
        self.assertEqual(p.handle("confirm-native"), "home-os")
        self.assertEqual(
            self.sent, [("agent", dict(op="local", text="agent-goal " + text, _sid="3"))]
        )
        with self.assertRaises(ValueError):
            p.handle("confirm-native")

    def test_unchanged_special_entries(self):
        p = self.p
        p.handle("compose_note")
        p.input_text = "打开设置"
        p.handle("send")
        self.assertEqual(self.sent, [("note", dict(text="打开设置", _sid="3"))])
        p.item = {"question": "打开相机"}
        p.handle("ask")
        p.handle("send")
        self.assertEqual(p.page, "预览")
        self.assertEqual(len(self.sent), 1)
        self.send("/memory")
        self.assertEqual(p.page, "记忆")
        self.send("/skills")
        self.assertEqual(p.page, "Agent 技能")
        with patch("harness.register_chat") as register:
            self.send("请两分钟后提醒我喝水")
            self.assertEqual(self.sent[-1][0], "tasks")
            register.assert_called_once()

    def test_external_prefill_never_direct(self):
        p = self.p
        p.item = {"title": "本机任务 执行 free -m"}
        p._dispatch(("quote", "打开设置"))
        p.handle("send")
        self.assertEqual(p.page, "详情")
        self.assertFalse(self.sent)
        self.assertEqual(p.item["kind"], "goal")
        self.assertEqual(p.item["action"], "confirm-native")

    def test_manual_shortcuts(self):
        self.send("本机任务 计算 6*7然后核对 42")
        self.assertEqual(
            self.sent, [("agent", dict(op="local", text="计算 6*7然后核对 42", _sid="3"))]
        )
        with patch.object(self.p, "start_local") as start:
            self.send("在终端执行 free -m")
            start.assert_called_once_with("在终端执行 free -m")
