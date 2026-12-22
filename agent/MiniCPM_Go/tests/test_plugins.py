"""Offline package, session, touch workflow and optional board Lua runner tests."""

from pathlib import Path
import json
import os
import platform
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import background
import plugins as lua
from panel import Panel

NATIVE = ROOT / "native" / "go-plugin"
BOARD = (
    sys.platform == "linux"
    and platform.machine().lower() in ("aarch64", "arm64")
    and NATIVE.is_file()
    and not NATIVE.is_symlink()
    and os.access(NATIVE, os.X_OK)
)
SAMPLE = lua.package("括号", "给本次文字加括号", 'return "【"..input.."】"')


class Packaging(unittest.TestCase):
    def test_canonical_round_trip(self):
        for spec in [SAMPLE] + [lua.package(*v) for v in lua.BUILTIN]:
            pretty = json.dumps(spec, ensure_ascii=True, indent=2)
            self.assertEqual(lua.decode(pretty), spec)
            self.assertEqual(lua.ident(lua.decode(pretty)), lua.ident(spec))
            self.assertEqual(len(lua.ident(spec)), 64)
            self.assertFalse(lua.encode(spec).startswith("\ufeff"))
        self.assertNotEqual(lua.ident(SAMPLE), lua.ident(dict(SAMPLE, code="return input")))

    def test_reject_bad_envelopes(self):
        bad = [
            None,
            [],
            {"format": "pineacam.lua.v1"},
            dict(SAMPLE, on=True),
            dict(SAMPLE, format="other"),
            dict(SAMPLE, name=""),
            dict(SAMPLE, name="字" * 19),
            dict(SAMPLE, description="a\nb"),
            dict(SAMPLE, description="x" * 111),
            dict(SAMPLE, code=123),
            dict(SAMPLE, code="   "),
            dict(SAMPLE, code="\0"),
            dict(SAMPLE, code="\x1bLua"),
            dict(SAMPLE, code="字" * 2390),
            dict(SAMPLE, code="x" * 7169),
            dict(SAMPLE, code="x" * 5 + "\u202e"),
        ]
        raw = [lua.encode(x) for x in bad]
        raw.extend(
            [
                '{"name":"a",' + lua.encode(SAMPLE)[1:],
                lua.encode(SAMPLE) + "{}",
                " " * 11000 + lua.encode(SAMPLE),
                "[" * 4000 + "]" * 4000,
            ]
        )
        for body in raw:
            with self.subTest(body=body[:40]), self.assertRaises(ValueError):
                lua.decode(body)
        for value in (None, {}, b"{}"):
            self.assertRaises(ValueError, lua.decode, value)
        self.assertEqual(len(lua.decode(lua.encode(dict(SAMPLE, code="a" * 7168)))["code"]), 7168)

    def test_exact_subprocess_protocol(self):
        with patch.object(
            lua.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "完成".encode())
        ) as runner:
            self.assertEqual(lua.run(SAMPLE, "你好\nA"), "完成")
            self.assertEqual(runner.call_args.args, ([str(lua.RUNNER)],))
            opt = runner.call_args.kwargs
            src = SAMPLE["code"].encode()
            self.assertEqual(
                opt["input"], str(len(src)).encode() + b"\n" + src + "你好\nA".encode()
            )
            self.assertTrue(opt["close_fds"])
            self.assertEqual(opt["env"], {})
            self.assertEqual(opt["cwd"], "/")
            self.assertFalse(opt.get("shell"))
            self.assertLessEqual(opt["timeout"], 2)
            self.assertEqual(opt["stderr"], subprocess.DEVNULL)
            lua.run(SAMPLE, "x" * 8192)
            for invalid in ("", "  ", "\0", "x" * 8193, "字" * 2731):
                with self.assertRaises(ValueError):
                    lua.run(SAMPLE, invalid)
            self.assertEqual(runner.call_count, 2)

    def test_runner_errors_do_not_leak_stderr(self):
        for code, data in [
            (12, b""),
            (13, b""),
            (14, b""),
            (15, b""),
            (16, b""),
            (-9, b""),
            (0, b"\xff"),
            (0, b""),
            (0, b"\x00"),
            (0, b"\x1b[31m"),
            (0, b"y" * 8193),
            (0, "测".encode() * 2731),
        ]:
            result = subprocess.CompletedProcess([], code, data, b"untrusted detail")
            with (
                self.subTest(code=code, data=data[:3]),
                patch.object(lua.subprocess, "run", return_value=result),
            ):
                with self.assertRaises(ValueError) as err:
                    lua.run(SAMPLE, "one")
                self.assertNotIn("untrusted detail", str(err.exception))
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired("runner", 1.6)):
            with (
                patch.object(lua.subprocess, "run", side_effect=failure),
                self.assertRaises(ValueError),
            ):
                lua.run(SAMPLE, "one")


class Workspace:
    def __init__(self):
        self.files = {"notes.txt": "user notes", "demo.plugin.json": lua.encode(SAMPLE)}
        self.truncated = False

    def __call__(self, route, **args):
        if route == "home":
            return {"session": {"id": "1"}}
        if route != "files" or str(args["_sid"]) != "1":
            raise AssertionError((route, args))
        if args["op"] == "list":
            return {"files": [{"name": n} for n in self.files]}
        name = args["name"]
        if args["op"] == "read":
            body = self.files[name]
            return {"text": body, "size": str(len(body.encode()) + int(self.truncated))}
        assert args["op"] == "create" and name not in self.files
        self.files[name] = args["text"]
        return {}


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.path.chmod(0o700)
        for mod, key, value in (
            (background, "UI", self.path),
            (background, "TALK", self.path / "talk.json"),
        ):
            p = patch.object(mod, key, value)
            p.start()
            self.addCleanup(p.stop)
        runner = patch.object(lua, "run", return_value="【测试】")
        self.run_lua = runner.start()
        self.addCleanup(runner.stop)
        self.lib = lua.Library(1)
        self.key = lua.ident(SAMPLE)
        self.service = Workspace()

    def panel(self):
        self.assertTrue(issubclass(Panel, lua.PluginsUI))
        return Panel(self.service)

    def show(self, p, page):
        self.assertEqual(p.page, page)
        self.assertEqual(p.render().size, (640, 480))
        self.assertNotIn((20, 250, 310, 332), [xy for xy, key in p.actions])
        for (l, t, r, b), key in p.actions:
            self.assertTrue(0 <= l < r <= 640 and 0 <= t < b <= 480, key)

    def test_permissions_are_session_local_and_rechecked(self):
        self.lib.change("add", SAMPLE)
        self.assertFalse(lua.Library("1").listing()[self.key]["on"])
        self.assertNotIn(self.key, lua.Library("2").listing())
        self.assertRaises(ValueError, self.lib.execute, self.key, "测试")
        self.assertRaises(ValueError, self.lib.change, "add", SAMPLE)
        self.lib.change("toggle", SAMPLE)
        self.assertTrue(self.lib.listing()[self.key]["on"])
        self.assertEqual(self.lib.execute(self.key, "测试"), "【测试】")
        self.lib.change("toggle", SAMPLE)
        self.assertRaises(ValueError, self.lib.execute, self.key, "测试")
        self.lib.change("remove", SAMPLE)
        self.assertRaises(ValueError, self.lib.execute, self.key, "测试")
        self.run_lua.assert_called_once_with(SAMPLE, "测试")
        for entry in lua.BUILTIN:
            self.assertRaises(ValueError, self.lib.change, "remove", lua.package(*entry))
        for bad in ("../1", "-1", "笔记", "1.0", "001/2", "9" * 15):
            self.assertRaises(ValueError, lua.Library, bad)

    def test_local_store_integrity_and_count(self):
        for n in range(32):
            self.lib.change("add", dict(SAMPLE, name="测试" + str(n)))
        self.assertRaises(ValueError, self.lib.change, "add", SAMPLE)
        for data in (
            [1],
            {self.key: {"on": "yes", "spec": SAMPLE}},
            {self.key: {"on": True, "spec": dict(SAMPLE, code="return input")}},
        ):
            self.lib.path.write_text(lua.encode(data), "utf8")
            self.assertRaises(ValueError, self.lib.listing)
        self.lib.path.write_text(" " * 500001, "ascii")
        self.assertRaises(ValueError, self.lib.listing)
        self.run_lua.assert_not_called()

    def test_touch_import_review_run_export_remove(self):
        p = self.panel()
        p.input_text = "原对话草稿"
        p.handle("lab:more")
        self.show(p, "进阶工具")
        p.tap(449, 145)
        self.show(p, "代码插件")
        p.tap(310, 434)
        self.show(p, "导入代码")
        self.assertEqual(p.item["files"], ["demo.plugin.json"])
        p.tap(179, 103)
        self.show(p, "详情")
        self.assertIn(SAMPLE["code"], p.item["body"])
        self.assertIn(self.key, p.item["body"])
        self.assertNotIn(self.key, self.lib.listing())
        # A later file edit cannot replace the exact code shown at confirmation.
        self.service.files["demo.plugin.json"] = lua.encode(dict(SAMPLE, code="return input"))
        p.tap(142, 358)
        self.show(p, "插件管理")
        self.assertFalse(self.lib.listing()[self.key]["on"])
        self.assertNotIn("plugin:ask", [key for _, key in p.actions])
        p.tap(110, 253)
        self.show(p, "详情")
        self.assertIn(SAMPLE["code"], p.item["body"])
        p.handle("back")
        self.show(p, "插件管理")
        p.tap(110, 342)
        self.show(p, "插件管理")
        p.tap(247, 424)
        self.show(p, "键入")
        self.assertEqual(p.input_text, "")
        p.input_text = "测试"
        p.handle("send")
        self.show(p, "详情")
        self.assertEqual(p.input_text, "原对话草稿")
        self.run_lua.assert_not_called()
        p.tap(162, 355)
        self.show(p, "详情")
        self.run_lua.assert_called_once_with(SAMPLE, "测试")
        self.assertEqual(p.item["body"], "【测试】")
        self.assertEqual(len(self.service.files), 2)
        p.tap(167, 351)
        self.assertTrue(
            any(n.endswith(".txt") and text == "【测试】" for n, text in self.service.files.items())
        )
        p.banner = ""
        p.handle("back")
        self.show(p, "插件管理")
        p.tap(421, 263)
        exports = [
            text
            for name, text in self.service.files.items()
            if name.startswith("Lua-") and name.endswith(".plugin.json")
        ]
        self.assertEqual([lua.decode(text) for text in exports], [SAMPLE])
        p.banner = ""
        p.tap(456, 344)
        self.show(p, "详情")
        self.assertIn(self.key, self.lib.listing())
        p.tap(231, 355)
        self.show(p, "代码插件")
        self.assertNotIn(self.key, self.lib.listing())
        p.handle("back")
        self.show(p, "进阶工具")

    def test_truncated_file_and_changed_session(self):
        p = self.panel()
        p.handle("plugin:home")
        p.handle("plugin:files")
        self.service.truncated = True
        self.assertRaises(ValueError, p.handle, ("plugin", "preview", "demo.plugin.json"))
        self.assertRaises(ValueError, p.handle, ("plugin", "preview", "absent.json"))
        self.service.truncated = False
        p.handle(("plugin", "preview", "demo.plugin.json"))
        p.sid = "2"
        self.assertRaises(ValueError, p.handle, "plugin:add")
        self.assertFalse(self.lib.state())
        self.run_lua.assert_not_called()


@unittest.skipUnless(BOARD, "requires an executable native/go-plugin on AArch64 Linux")
class NativeRunner(unittest.TestCase):
    """Exercise only the actual compiled sandbox, never a host Lua interpreter."""

    def setUp(self):
        p = patch.object(lua, "RUNNER", NATIVE)
        p.start()
        self.addCleanup(p.stop)

    def raw(self, data):
        return subprocess.run(
            [str(NATIVE)],
            cwd="/",
            env={},
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=2,
            close_fds=True,
        )

    def code(self, source, data=b"hello"):
        return self.raw(str(len(source)).encode() + b"\n" + source + data)

    def test_builtins(self):
        answers = [
            ("你好\nA", "字符 4 · 非空行 2 · 字节 8"),
            ("1 -3 5", "3 次采样 · 最小 -3 · 最大 5 · 均值 1.000"),
            ("甲\n 乙\n甲\n", "• 甲\n• 乙"),
        ]
        self.assertEqual(len(lua.BUILTIN), len(answers))
        for item, (text, expected) in zip(lua.BUILTIN, answers):
            self.assertEqual(lua.run(lua.package(*item), text), expected)

    def test_restricted_libraries_and_clean_state(self):
        source = b"""if os or io or package or require or load or loadfile or dofile or debug or
            coroutine or collectgarbage or getmetatable or setmetatable or string.dump or print or
            pcall or xpcall or _G then return 'unexpected' end
            marker=1
            return 'isolated'"""
        self.assertEqual(self.code(source).stdout, b"isolated")
        self.assertEqual(self.code(b"return marker or 'fresh'").stdout, b"fresh")

    def test_runtime_limits_and_return_type(self):
        for code, status in (
            (b"return 1", 16),
            (b"return ''", 16),
            (b"return {}", 16),
            (b"return string.rep('x',8193)", 16),
            (b"return string.rep('x',4194304)", 15),
            (b"while true do end", 14),
            (b"return (", 13),
            (b"\x1bLua", 13),
        ):
            with self.subTest(source=code):
                result = self.code(code)
                self.assertEqual(result.returncode, status)
                self.assertFalse(result.stdout)
        self.assertEqual(self.code(b"return input", b"x" * 8192).stdout, b"x" * 8192)
        self.assertEqual(self.code(b"return input" + b" " * (7168 - 12)).stdout, b"hello")
        self.assertRaises(ValueError, lua.run, dict(SAMPLE, code="return string.char(255)"), "abc")

    def test_frame_bounds(self):
        for frame in (
            b"",
            b"0\n",
            b"99999\n",
            b"12\nreturn",
            b"oops\n",
            b"12x\nreturn input",
            b" 12\nreturn input",
            b"+12\nreturn input",
            b"12\nreturn input" + b"x" * 8193,
        ):
            with self.subTest(frame=frame[:24]):
                self.assertEqual(self.raw(frame).returncode, 11)


if __name__ == "__main__":
    unittest.main()
