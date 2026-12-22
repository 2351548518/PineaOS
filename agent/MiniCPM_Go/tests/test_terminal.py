"""Offline unit and touch tests for the local console. No SSH, devices, model or board data."""

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel
from terminal_ui import TerminalUI
import terminal_worker as tw


class Lab(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(folder.name)
        self.ws = Path("files/1")
        self.ws.mkdir(parents=True)
        Path("files/2").mkdir()
        Path("files/2/other.txt").write_text("OTHER", encoding="utf-8")
        Path("map.key").write_text("PRIVATE", encoding="utf-8")
        self.write("one.txt", "alpha\nomega\nalpha")
        self.write("空 格.md", "三\n五\n三\n三")
        self.write("sum.py", "s = 0\nfor i in range(6):\n    s += i\nprint('sum', s)\n")
        self.write("n.json", '{"items":[2,3]}')
        self.write("t.csv", "x,y\n5,1\n7,2\n")
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE jobs(id INTEGER PRIMARY KEY, sid INTEGER, kind TEXT, text TEXT,
              output TEXT DEFAULT '', state TEXT DEFAULT 'running', due INT DEFAULT 100);
            CREATE TABLE events(sid INTEGER,kind TEXT,text TEXT,ts INT);
        """)

    def write(self, name, text):
        (self.ws / name).write_bytes(text.encode("utf-8"))

    def cmd(self, line):
        return tw.run_command("1", line)

    def add_job(self, cmd):
        with self.db:
            job_id = self.db.execute(
                "INSERT INTO jobs(sid,kind,text) VALUES(1,'terminal',?)", (cmd,)
            ).lastrowid
        return self.row(job_id)

    def row(self, job_id):
        return self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def test_workdir(self):
        self.assertEqual(self.cmd("pwd"), "工作区 /1")
        self.assertNotIn("other.txt", self.cmd("ls"))
        self.assertNotIn("map.key", self.cmd("ls"))
        self.assertIn("空 格.md", self.cmd("ls"))
        self.assertIn("5 个", self.cmd("du"))
        self.assertIn("为空", tw.run_command(99, "ls"))
        self.assertFalse(Path("files/99").exists())
        self.assertEqual(tw.run_command(2, "cat other.txt"), "OTHER")

    def test_text_pipeline(self):
        self.assertEqual(self.cmd('cat "空 格.md" | sort | uniq | wc -l'), "2")
        self.assertEqual(self.cmd("head -n 1 one.txt"), "alpha")
        self.assertEqual(self.cmd("tail -n 2 one.txt | head -n 1"), "omega")
        self.assertEqual(self.cmd("cat one.txt | grep alpha | wc -l"), "2")
        self.assertEqual(self.cmd("cat one.txt | grep missing | wc -l"), "0")
        self.assertEqual(self.cmd("grep 三 | wc -l"), "3")
        data = (self.ws / "空 格.md").read_bytes()
        self.assertEqual(int(self.cmd('wc -c "空 格.md"')), len(data))
        self.assertEqual(self.cmd('sha256 "空 格.md"'), hashlib.sha256(data).hexdigest())
        self.assertEqual(json.loads(self.cmd("json n.json")), {"items": [2, 3]})
        self.assertIn("均值 6", self.cmd("cat t.csv | csv"))
        self.assertIn("0 项失败", self.cmd("check"))
        self.write("long.md", "a" * 48000)
        self.assertIn("输出已截断", self.cmd("cat long.md"))
        self.write("long.md", "a" * 48001)
        with self.assertRaises(tw.CommandError):
            self.cmd("head long.md")

    def test_no_system_access(self):
        for line in (
            "cat ../map.key",
            "cat ../2/other.txt",
            "cat /tmp/one.txt",
            "cat .hidden.txt",
            "cat x.cfg",
            "cat .",
            "cat map.key",
            "cat /proc/self/status",
            "cat other.txt",
            "ls;date",
            "ls && help",
            "ls | sh",
            "ls | | wc",
            "cat one.txt > x.txt",
            "ls $(pwd)",
            "ls | cat ../map.key",
            "ls | wc | wc | wc | wc | wc | wc",
            "cat a\\b.txt",
            "cat x.txt\ndate",
            "cat | wc",
            "pwd | sample",
            "run a.txt",
            "calc 2**999999",
            "sample 0",
            "sample 13",
            "cat " + "x" * 760 + ".txt",
        ):
            with self.subTest(line=line), self.assertRaises((ValueError, FileNotFoundError)):
                self.cmd(line)
        with self.assertRaises(tw.CommandError):
            tw.run_command("../", "ls")

    def test_hardlink(self):
        try:
            os.link(Path("map.key"), self.ws / "alias.txt")
        except OSError:
            self.skipTest("hard links not available")
        self.assertNotIn("alias.txt", self.cmd("ls"))
        with self.assertRaises(tw.CommandError):
            self.cmd("cat alias.txt")

    @unittest.skipUnless(os.name == "posix", "Test dirfd and symlinks on the board")
    def test_posix_links(self):
        (self.ws / "link.txt").symlink_to(Path("../../map.key"))
        Path("files/3").symlink_to(Path("2"), target_is_directory=True)
        os.mkfifo(self.ws / "pipe.txt")
        for cmd in ("cat link.txt", "cat pipe.txt"):
            with self.assertRaises(tw.CommandError):
                self.cmd(cmd)
        with self.assertRaises(tw.CommandError):
            tw.run_command(3, "ls")
        with tw.Workspace(1) as ws:
            self.ws.rename(self.ws.with_name("old"))
            self.ws.symlink_to(Path("2"), target_is_directory=True)
            self.assertEqual(ws.read("one.txt"), "alpha\nomega\nalpha")

    def test_arithmetic(self):
        self.assertEqual(self.cmd("run sum.py"), "sum 15")
        self.assertEqual(self.cmd("calc round(sqrt(64)*pi, 2)"), "25.13")
        self.assertEqual(self.cmd("calc (8+5)**2"), "169")
        self.write("conditional.py", "for n in range(6):\n if n%2==1: print(n)")
        self.assertEqual(self.cmd("run conditional.py"), "1\n3\n5")
        self.write("bad.py", "def wrong")
        with self.assertRaises(tw.CommandError) as caught:
            self.cmd("check")
        self.assertIn("bad.py", str(caught.exception))
        self.write("bad.csv", "a,b\n4")
        with self.assertRaises(tw.CommandError):
            self.cmd("check bad.csv")
        self.write("bad.json", "{")
        with self.assertRaises(tw.CommandError):
            self.cmd("check bad.json")
        self.write("bad.json", '{"bad": NaN}')
        with self.assertRaises(tw.CommandError):
            self.cmd("json bad.json")

    def test_restricted_script(self):
        for code in (
            "import os",
            "print(open('map.key'))",
            "print(__import__('os'))",
            "print((1).__class__)",
            "print(9 ** 3000)",
            "while True: pass",
            "for i in range(1000000): pass",
            "print([x for x in range(10)])",
            "print('a' * 1000000)",
            "eval('1')",
            "print(globals())",
            "for x in range(7000): print(55)",
            "try:\n pass\nexcept:\n pass",
        ):
            self.write("reject.py", code)
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.cmd("run reject.py")
        self.write("check.py", "open('probe.txt', 'w').write('changed')")
        self.assertIn("通过", self.cmd("check check.py"))
        self.assertFalse(Path("probe.txt").exists())

    def test_execute(self):
        for cmd, state in (
            ("run sum.py", "done"),
            ("calc 1/0", "failed"),
            ("ls ;", "failed"),
            ("cat missing.txt", "failed"),
            ("check", "done"),
        ):
            job = self.add_job(cmd)
            tw.execute(self.db, job)
            self.assertEqual(self.row(job["id"])["state"], state)
            self.assertNotIn("PRIVATE", self.row(job["id"])["output"])
        events = list(self.db.execute("SELECT text FROM events"))
        self.assertEqual(len(events), 5)
        self.assertTrue(all("sum 15" not in e["text"] for e in events))

    def test_progress_and_cancel(self):
        job = self.add_job("sample 4")

        def cancel(_):
            self.assertEqual(self.row(job["id"])["output"], "test sample")
            with self.db:
                self.db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (job["id"],))

        with (
            patch.object(tw, "snapshot", return_value="test sample"),
            patch.object(tw.time, "sleep", cancel),
        ):
            tw.execute(self.db, job)
        self.assertEqual(self.row(job["id"])["state"], "cancelled")
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def rpc(self, route, **args):
        self.assertEqual(args.get("_sid"), "1")
        if route == "files":
            if args["op"] == "create":
                self.write(args["name"], args["text"])
                return {}
            return {"files": [{"name": "sum.py", "size": "51"}]}
        self.assertEqual(route, "tasks")
        if args["op"] == "add":
            self.assertEqual(args["kind"], "terminal")
            job = self.add_job(args["text"])
            tw.execute(self.db, job)
            return {"id": str(job["id"])}
        self.assertEqual(args["op"], "list")
        return {
            "jobs": [
                {k: str(v) for k, v in dict(r).items()}
                for r in self.db.execute("SELECT * FROM jobs")
            ]
        }

    def test_ui(self):
        self.assertTrue(issubclass(Panel, TerminalUI))
        ui = Panel(self.rpc)
        ui.sid = "1"
        ui.input_text = "original"
        ui.goto("终端")

        def tap(x, y):
            self.assertEqual(ui.render().size, (640, 480))
            ui.tap(x, y)

        tap(60, 443)  # quick commands
        tap(304, 152)  # check
        tap(289, 373)  # save
        self.assertIn("通过", (self.ws / "terminal-1.log").read_text("utf8"))
        ui.banner = ""
        tap(289, 444)  # pick a file
        tap(51, 101)  # sum.py
        tap(244, 343)  # run
        self.assertEqual(self.row(2)["output"], "sum 15")
        tap(548, 449)  # keyboard
        tap(567, 274)  # l
        tap(130, 274)  # s
        tap(530, 439)  # submit
        self.assertEqual(self.row(3)["text"], "ls")
        self.assertEqual(ui.input_text, "original")
        tap(557, 94)  # history
        tap(51, 262)  # first check command
        ui.render()
        self.assertEqual(ui.item["job"]["id"], "1")
        ui.goto("首页")
        ui.goto("终端")
        ui.render()
        self.assertEqual(ui.item["job"]["id"], "3")


if __name__ == "__main__":
    unittest.main(verbosity=2)
