"""No board, credentials, model, web or real workspace required."""

from pathlib import Path
import json
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import agent_context as a
import agent_store

SKILL = "---\nname: review\ndescription: 核对步骤\n---\n只检查用户给出的计划。"


class Context(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        swap = patch.object(a, "DATA", Path(temp.name))
        swap.start()
        self.addCleanup(swap.stop)
        workspace = patch.object(a, "UI", Path(temp.name) / "ui")
        workspace.start()
        self.addCleanup(workspace.stop)

    def test_local_and_public_are_separate(self):
        self.assertIsNone(a.local_command(1, "打开相机"))
        self.assertIn("仅本地", a.local_command(1, "记住我的偏好是 私有甲"))
        self.assertIn("私有甲", a.local_command(1, "查看记忆"))
        self.assertEqual(a.context(1), "")
        self.assertEqual(a.model_tool(1, "go_memory", {"op": "list"}), {"memories": []})
        private, shared = agent_store.paths(a.DATA, 1, "memory")
        self.assertNotIn("私有甲", shared.read_text("utf8"))
        if os.name == "posix":
            self.assertEqual(private.stat().st_mode & 0o777, 0o600)
            self.assertEqual(shared.stat().st_mode & 0o777, 0o640)
        self.assertIn("第 1", a.local_command(1, "允许模型使用第 1 条记忆"))
        self.assertIn("私有甲", a.context("1"))
        self.assertEqual(a.model_tool(1, "memory", {"op": "get", "id": 1})["text"], "私有甲")
        self.assertEqual(a.context(2), "")
        self.assertNotIn("私有甲", a.local_command(2, "查看记忆"))
        self.assertIn("取消", a.local_command(1, "取消共享第 1 条记忆"))
        self.assertEqual(a.context(1), "")
        a.local_command(1, "忘记第 1 条记忆")
        self.assertNotIn("私有甲", a.local_command(1, "查看记忆"))
        self.assertIn("第 2", a.local_command(1, "允许模型记住：偏好简短回答"))
        self.assertIn("偏好简短回答", a.context(1))

    def test_secret_and_mutating_tools(self):
        for secret in (
            "密码是1234",
            "api_key=FAKE",
            "sk-faketoken",
            "Bearer BAD",
            "x" * 201,
            "",
            "我的偏好是",
            "ｓｋ－ａｂｃ",
        ):
            self.assertIn("失败", a.local_command(7, "记住：" + secret))
        self.assertEqual(a.local_command(7, "查看记忆"), "还没有记忆")
        for route, args in (
            ("memory", {"op": "delete"}),
            ("memory", {"op": "get", "id": True}),
            ("skill", {"op": "load", "name": "../other"}),
            ("skill", {"op": "list", "sid": 2}),
            ("skill", {"op": "import"}),
        ):
            with self.assertRaises(ValueError):
                a.model_tool(7, route, args)
        self.assertIn("失败", a.local_command("../7", "记住：测试"))

    def test_import_by_explicit_command_only(self):
        def service(route, **args):
            self.assertEqual((route, args), ("files", dict(op="read", name="SKILL.md", _sid="1")))
            return {"text": SKILL}

        self.assertIn("board-status", a.local_command(1, "列出技能"))
        self.assertIn("回执", a.local_command(1, "查看技能 screen"))
        self.assertIn("启用技能 review", a.local_command(1, "导入 SKILL.md", service))
        _, shared = agent_store.paths(a.DATA, 1, "skills")
        self.assertNotIn("review", shared.read_text("utf8"))
        self.assertIn("只检查", a.local_command(1, "查看技能 review"))
        with self.assertRaises(ValueError):
            a.model_tool(1, "skill", dict(op="load", name="review"))
        self.assertIn("已启用", a.local_command(1, "启用技能 review"))
        self.assertIn("核对步骤", a.local_command(1, "列出技能"))
        self.assertNotIn("review", a.local_command(2, "列出技能"))
        result = a.model_tool(1, "go_skill", dict(op="load", name="review"))
        self.assertIn("只检查", result["text"])
        self.assertIn("不能", result["notice"])
        self.assertNotIn("只检查", a.context(1))
        self.assertIn("已禁用", a.local_command(1, "禁用技能 review"))
        with self.assertRaises(ValueError):
            a.model_tool(1, "skill", dict(op="load", name="review"))
        a.local_command(1, "启用技能 review")
        a.local_command(1, "导入 SKILL.md", service)
        with self.assertRaises(ValueError):
            a.model_tool(1, "skill", dict(op="load", name="review"))
        a.local_command(1, "删除技能 review")
        self.assertNotIn("review", a.local_command(1, "列出技能"))

    def test_independent_switches_and_private_files(self):
        a.local_command(5, "允许模型记住：我的偏好")
        mem = agent_store.paths(a.DATA, 5, "memory")
        skill = agent_store.paths(a.DATA, 5, "skills")
        self.assertTrue(all(p.exists() for p in mem))
        self.assertFalse(any(p.exists() for p in skill))
        before = [p.read_bytes() for p in mem]
        a.local_command(5, "关闭技能")
        self.assertEqual(before, [p.read_bytes() for p in mem])
        self.assertTrue(all(p.exists() for p in skill))
        self.assertIn("我的偏好", a.context(5))
        self.assertEqual(a.model_tool(5, "skill", {"op": "list"})["skills"], [])
        self.assertTrue(a.model_tool(6, "skill", {"op": "list"})["skills"])
        with self.assertRaises(ValueError):
            a.model_tool(5, "skill", {"op": "load", "name": "screen"})
        a.local_command(5, "开启技能")
        before = [p.read_bytes() for p in skill]
        a.local_command(5, "关闭记忆")
        self.assertEqual(before, [p.read_bytes() for p in skill])
        self.assertEqual(a.context(5), "")
        self.assertIn("已关闭", a.local_command(5, "记住：不应保存"))
        self.assertTrue(a.model_tool(5, "skill", {"op": "list"})["skills"])
        a.local_command(5, "开启记忆")
        self.assertIn("我的偏好", a.context(5))
        self.assertNotIn("不应保存", a.local_command(5, "查看记忆"))

    def test_slash_requires_an_enabled_skill_and_preserves_arguments(self):
        self.assertIsNone(a.slash(1, "参考 /screen 命令"))
        self.assertEqual(a.slash(1, "/screen")["arguments"], "")
        a.local_command(1, "导入 SKILL.md", lambda *args, **kw: {"text": SKILL})
        with self.assertRaises(ValueError):
            a.slash(1, "/review")
        a.local_command(1, "启用技能 review")
        result = a.slash(1, "/review 检查这一项")
        self.assertEqual(
            result, dict(name="review", arguments="检查这一项", text="只检查用户给出的计划。")
        )
        for command in ("/../review", "/review 密码是xxx", "/review\n打开相机", "/review-other"):
            with self.assertRaises(ValueError):
                a.slash(1, command)
        with self.assertRaises(ValueError):
            a.slash(2, "/review")
        a.local_command(1, "关闭技能")
        with self.assertRaises(ValueError):
            a.slash(1, "/review")

    def test_bad_skills(self):
        for content in (
            "#!python",
            SKILL.replace("review", "screen"),
            SKILL + "密码=example",
            SKILL + "a" * 1801,
        ):
            self.assertIn(
                "失败",
                a.local_command(1, "导入工作区的SKILL.md", lambda *args, **kw: {"text": content}),
            )
        self.assertNotIn("review", a.local_command(1, "列出技能"))

    def test_file_frontmatter_carries_both_invocation_policies(self):
        for flags, manual, automatic in (
            ("user-invocable: false", False, True),
            ("disable-model-invocation: true", True, False),
            ("user-invocable: false\ndisable-model-invocation: true", False, False),
        ):
            text = "---\n" + flags + "\ndescription: >\n  核对\n  计划\nname: review\n---\n核对 $0"
            reply = a.local_command(1, "导入 SKILL.md", lambda *args, **kw: {"text": text})
            if not (manual or automatic):
                self.assertIn("失败", reply)
                continue
            self.assertIn("已导入", reply)
            self.assertIn("已启用", a.local_command(1, "启用技能 review"))
            if manual:
                self.assertIn("核对 文件", a.slash(1, "/review 文件")["text"])
            else:
                with self.assertRaises(ValueError):
                    a.slash(1, "/review 文件")
            self.assertEqual(
                automatic,
                "review"
                in {row["name"] for row in a.model_tool(1, "skill", {"op": "list"})["skills"]},
            )
            a.local_command(1, "删除技能 review")

    def test_zip_and_references_stay_local(self):
        inbox = a.UI / "inbox"
        inbox.mkdir(parents=True)
        with zipfile.ZipFile(inbox / "demo.zip", "w") as archive:
            archive.writestr("review/SKILL.md", SKILL)
            archive.writestr("review/references/guide.md", "只在本地显示的正文")
        self.assertIn("启用技能 review", a.local_command(1, "导入技能 demo.zip"))
        with self.assertRaises(ValueError):
            a.model_tool(1, "skill", dict(op="load", name="review"))
        self.assertEqual(a.local_command(1, "查看参考 review"), "references/guide.md")
        prompt = "查看参考 review references/guide.md"
        self.assertEqual(a.local_command(1, prompt), "只在本地显示的正文")
        self.assertIn("未找到", a.local_command(2, prompt))
        self.assertIn("失败", a.local_command(1, "查看参考 review references/../SKILL.md"))
        self.assertNotIn("已导入", a.local_command(1, "导入技能 ../demo.zip"))
        self.assertIn("已启用", a.local_command(1, "启用技能 review"))
        _, shared = agent_store.paths(a.DATA, 1, "skills")
        snap = shared.read_bytes()
        self.assertEqual(a.local_command(1, prompt), "只在本地显示的正文")
        self.assertEqual(shared.read_bytes(), snap)
        self.assertNotIn("只在本地显示的正文", snap.decode())
        self.assertNotIn("guide.md", snap.decode())
        with self.assertRaises(ValueError):
            a.model_tool(
                1, "skill", dict(op="load", name="review", reference="references/guide.md")
            )

    def test_directory_policies_and_frozen_activation(self):
        a.UI.mkdir()
        items = {
            name: dict(
                name=name,
                description="测试说明",
                text="版本一 $ARGUMENTS",
                disable_model_invocation=name == "manual",
                user_invocable=name != "automatic",
            )
            for name in ("check", "manual", "automatic")
        }
        module = SimpleNamespace(
            discover=lambda ui, sid: list(items.values()),
            load=lambda ui, sid, name, args=None: items[name],
            render=lambda text, args: text.replace("$ARGUMENTS", args),
        )

        def names():
            return {r["name"] for r in a.model_tool(1, "skill", {"op": "list"})["skills"]}

        with patch.dict(sys.modules, skill_packages=module):
            self.assertIn("目录待启用", a.local_command(1, "列出技能"))
            self.assertNotIn("check", names())
            for name in items:
                self.assertIn("已启用目录技能", a.local_command(1, "启用技能 " + name))
            self.assertNotIn("manual", names())
            self.assertIn("automatic", names())
            self.assertIn("check", names())
            self.assertEqual(a.slash(1, "/manual hello")["text"], "版本一 hello")
            with self.assertRaises(ValueError):
                a.slash(1, "/automatic")
            with self.assertRaises(ValueError):
                a.model_tool(1, "skill", dict(op="load", name="manual"))
            items["check"]["text"] = "版本二"
            self.assertIn("版本一", a.slash(1, "/check")["text"])
            self.assertIn("已启用", a.local_command(1, "启用技能 check"))
            self.assertIn("版本二", a.slash(1, "/check")["text"])
            self.assertIn("已禁用", a.local_command(1, "禁用技能 check"))
            self.assertNotIn("check", names())
            self.assertIn("已删除", a.local_command(1, "删除技能 automatic"))
            self.assertNotIn("automatic", names())

    def test_paged_skill_exact_reassembly_including_escaping_and_emoji(self):
        body = "开头" + "\\\"\n" * 1500 + "中文内容😀" * 800 + "结束"
        raw = SKILL.split("只检查")[0] + body
        self.assertIn(
            "已导入", a.local_command(1, "导入 SKILL.md", lambda *args, **kw: {"text": raw})
        )
        self.assertIn("启用", a.local_command(1, "启用技能 review"))
        self.assertTrue(raw.endswith(a.slash(1, "/review")["text"]))
        offset = 0
        result = ""
        while True:
            part = a.model_tool(1, "go_skill", dict(op="load", name="review", offset=offset))
            self.assertLess(len(json.dumps(part, ensure_ascii=False)), 3000)
            self.assertEqual(part["offset"], len(result))
            result += part["text"]
            if "next_offset" not in part:
                break
            offset = part["next_offset"]
            self.assertEqual(len(result), offset)
        self.assertEqual(result, body)
        for off in (-1, True, len(body), "10", 2.0):
            with self.assertRaises(ValueError):
                a.model_tool(1, "skill", dict(op="load", name="review", offset=off))

    def test_harness_routes_offset_but_not_model_authored_skills(self):
        import harness

        self.assertIn("offset", harness.SCHEMA["go_skill"]["parameters"]["properties"])
        agent = harness.Harness(1, foreground=True)
        with patch.object(harness, "call", return_value={}):
            result = agent.invoke("ok", "go_skill", dict(op="load", name="screen", offset=1))
            self.assertEqual(result["offset"], 1)
            for number, payload in enumerate(
                (
                    dict(op="load", name="screen", offset=-1),
                    dict(op="list", offset=1),
                    dict(op="load", name="screen", offset=65536),
                    dict(op="enable", name="screen"),
                )
            ):
                self.assertIn("error", agent.invoke(number, "go_skill", payload))

    def test_project_directory_skill_and_sensitive_value_rejection(self):
        home = a.UI / "projects/3/.claude/skills/sample"
        home.mkdir(parents=True)
        doc = home / "SKILL.md"
        header = "---\nname: sample\ndescription: 检查输入\n---\n"
        doc.write_text(header + "保持密码和密钥私密。\n检查 $ARGUMENTS", encoding="utf8")
        self.assertIn("目录待启用", a.local_command(3, "列出技能"))
        self.assertNotIn("sample", a.local_command(4, "列出技能"))
        self.assertIn("已启用", a.local_command(3, "启用技能 sample"))
        self.assertIn("检查 第三项", a.slash(3, "/sample 第三项")["text"])
        a.local_command(3, "禁用技能 sample")
        for literal in (
            "密码是测试值",
            "token=abcdef",
            "sk-fixture",
            "Bearer abcd",
            "API_KEY: abcde",
        ):
            doc.write_text(header + literal, encoding="utf8")
            self.assertIn("失败", a.local_command(3, "启用技能 sample"))
            with self.assertRaises(ValueError):
                a.slash(3, "/sample")
        doc.write_text(
            header.replace("---\nname", "---\ndisable-model-invocation: true\nname")
            + "手动" * 4000,
            encoding="utf8",
        )
        self.assertIn("仅手动", a.local_command(3, "启用技能 sample"))
        self.assertEqual(a.slash(3, "/sample")["text"], "手动" * 4000)
        with self.assertRaises(ValueError):
            a.model_tool(3, "skill", dict(op="load", name="sample"))


if __name__ == "__main__":
    unittest.main()
