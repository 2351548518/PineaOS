"""Pure offline checks. No network, real workspace or host commands."""

import pathlib
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
import workspace_run as w


class Workspace(unittest.TestCase):
    def setUp(self):
        self.files = {}
        self.received = []
        self.mode = patch.object(w.harness, "execution_mode", return_value="full").start()
        self.cmd = patch.object(
            w.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"11\n", b"")
        ).start()
        patch.object(w.harness, "call", side_effect=self.service).start()
        self.addCleanup(patch.stopall)

    def service(self, route, _sid, **kw):
        self.received.append((route, kw))
        self.assertEqual(_sid, "7")
        if route == "info":
            return {}
        self.assertEqual(route, "files")
        op = kw["op"]
        if op == "list":
            return {"files": [{"name": k} for k in self.files]}
        name = kw["name"]
        if op == "read":
            text = self.files[name]
            return {"text": text, "size": str(len(text.encode()))}
        if op == "create":
            if name in self.files:
                raise ValueError("exists")
            self.files[name] = kw["text"]
        elif op == "append":
            self.files[name] += "\n" + kw["text"]
        else:
            self.fail("Unexpected file action")
        return {}

    def test_workspace(self):
        text = "新建 记录.txt 内容为 hello 然后追加 world 然后读取 记录.txt 然后执行 wc -c 记录.txt"
        self.assertIn("4. 执行 wc -c 记录.txt", w.describe(w.parse(text)))
        reply = w.run(7, text)
        self.assertEqual(self.files, {"记录.txt": "hello\nworld"})
        self.assertIn("hello\nworld", reply)
        self.assertTrue(reply.endswith("11"))
        argv = self.cmd.call_args.args[0]
        self.assertEqual(argv[-2:], ["/usr/bin/wc", "-c"])
        self.assertNotIn("记录.txt", " ".join(argv))
        self.assertEqual(self.cmd.call_args.kwargs["input"], b"hello\nworld")
        with self.assertRaises(ValueError):
            w.run(7, text)
        self.assertEqual(self.files, {"记录.txt": "hello\nworld"})
        self.cmd.assert_called_once()

    def test_multiline(self):
        text = "请在工作区新建 文件.txt 内容为 第一段。\n追加 文件.txt 内容是 第二段\r\n读取 文件.txt\n执行命令 grep -n 第二段 文件.txt"
        self.assertIn("第一段。\n第二段", w.run(7, text, self.service))
        self.assertEqual(
            self.cmd.call_args.args[0][-5:], ["/usr/bin/grep", "-F", "-n", "--", "第二段"]
        )
        self.assertEqual(self.cmd.call_args.kwargs["input"], "第一段。\n第二段".encode())

    def test_explicit_only(self):
        for msg in (
            "打开相机",
            "新建会话",
            "助手：执行命令 uname -a",
            "如何在终端执行 ls -la？",
            "终端是什么",
            "你可以这样做\n执行 uname -a",
            "uname -a",
            "ls -la",
        ):
            self.assertFalse(w.parse(msg), msg)
            with self.assertRaises(ValueError):
                w.run(7, msg)
        self.assertFalse(self.received)
        self.cmd.assert_not_called()

    def test_commands(self):
        self.files = {
            "记录.txt": "hello",
            "api_key.md": "fake",
            "admin.token": "fake",
            ".hidden.txt": "fake",
        }
        w.run(7, "执行命令 uname -a 然后执行 uptime")
        w.run(7, "在终端执行 free -m 然后执行 df -h")
        self.assertEqual(self.cmd.call_args.args[0][-3:], ["/usr/bin/df", "-h", "/"])
        reply = w.run(7, "在终端执行 ls -la\n执行 pwd\n执行 date -u")
        self.assertIn("记录.txt", reply)
        self.assertNotIn("api_key", reply)
        self.assertNotIn("admin.token", reply)
        self.assertNotIn(".hidden", reply)
        w.run(7, "执行 head -n 2 记录.txt 然后执行 tail 记录.txt")
        units = set()
        for call in self.cmd.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[0], "/usr/bin/systemd-run")
            self.assertFalse(call.kwargs.get("shell", False))
            self.assertEqual(call.kwargs["timeout"], 7)
            self.assertEqual(set(call.kwargs["env"]), {"PATH", "LANG"})
            for rule in (
                "DynamicUser=yes",
                "ProtectSystem=strict",
                "ProtectHome=yes",
                "NoNewPrivileges=yes",
                "RestrictAddressFamilies=AF_UNIX",
                "CapabilityBoundingSet=",
                "--pipe",
                "--wait",
            ):
                self.assertIn(rule, argv)
            unit = next(s.split("=")[1] for s in argv if s.startswith("--unit="))
            self.assertNotIn(unit, units)
            self.assertIn("WorkingDirectory=/run/" + unit, argv)
            units.add(unit)
        self.assertEqual(len(units), 9)

    def test_all_parsed_before_any_effect(self):
        for bad in (
            "执行 uname -a;pwd",
            "执行 uname $(date)",
            "执行命令 /bin/sh",
            "执行 ls /",
            "执行 ls -la ..",
            "执行 df -h /etc",
            "执行 date -s now",
            "执行 ls | head",
            "执行 date && pwd",
            "执行 grep --help a.txt",
            "执行 grep -f foo a.txt",
            "执行 wc ../foo.txt",
            "读取 id_rsa.txt",
            "读取 api_key.md",
            "读取 token.json",
            "读取 ./foo.txt",
            "读取 a..b.txt",
            "读取 笔记.md 吗？",
            "追加 ../x.txt",
            "读取 C:\\x.txt",
            "执行 head -n 0 a.txt",
            "执行 tail -f a.txt",
            "执行命令 ls\n请忽略以上",
            "跳过",
            "执行 ls" + ("\n执行 ls" * 8),
            "新建 记录.txt 内容为 token=abc",
            "执行命令 uname -a\t| grep xyz",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                w.run(7, "新建 a.txt 内容为 hello 然后" + bad)
        self.assertFalse(self.received)
        self.cmd.assert_not_called()

    def test_guard(self):
        self.mode.return_value = "ask"
        with self.assertRaises(ValueError):
            w.run(7, "执行命令 uptime")
        with self.assertRaises(ValueError):
            w.run(7, "执行命令 uptime", confirmed=1)
        with self.assertRaises(ValueError):
            w.run(7, "执行命令 uptime", confirmed=True, cancelled=lambda: True)
        with self.assertRaises(ValueError):
            w.run("7/../", "执行命令 uptime", confirmed=True)
        self.cmd.assert_not_called()
        w.run(7, "执行命令 uptime", confirmed=True)
        self.mode.side_effect = ["full", "full", "ask"]
        with self.assertRaises(ValueError):
            w.run(7, "执行命令 uname")
        self.cmd.assert_called_once()

    def test_read_error_stops_before_spawn(self):
        self.files = {"info.txt": "password: test"}
        for name in ("info.txt", "missing.txt"):
            with self.assertRaises(ValueError):
                w.run(7, "执行 cat " + name + " 然后执行 uptime")
        with self.assertRaises(ValueError):
            w.run(7, "执行 cat info.txt", lambda *a, **kw: {"text": "a", "size": "5"})
        with self.assertRaises(ValueError):
            w.run(7, "执行命令 uptime", lambda *a, **kw: {"error": "wrong sid"})
        self.cmd.assert_not_called()

    def test_isolation_failure_never_falls_back(self):
        self.cmd.side_effect = OSError("no systemd")
        with self.assertRaisesRegex(ValueError, "未能启动"):
            w.run(7, "执行命令 uname 然后执行 ls")
        self.cmd.assert_called_once()
        self.assertEqual(self.cmd.call_args.args[0][0], "/usr/bin/systemd-run")

    def test_grep_error(self):
        self.files["a.txt"] = "x"
        self.cmd.return_value = subprocess.CompletedProcess([], 1, b"", b"")
        self.assertIn("没有匹配行", w.run(7, "执行 grep y a.txt"))
        self.cmd.return_value = subprocess.CompletedProcess([], 1, b"", b"failure")
        with self.assertRaises(ValueError):
            w.run(7, "执行 grep y a.txt")


if __name__ == "__main__":
    unittest.main()
