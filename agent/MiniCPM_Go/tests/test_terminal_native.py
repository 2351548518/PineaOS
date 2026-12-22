"""Integration tests for the native worker. Creates private synthetic jobs only.

GO_TERMINAL=/absolute/path/to/go-terminal python3 -IB tests/test_terminal_native.py
"""

from pathlib import Path
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import time
import unittest

EXE = os.environ.get("GO_TERMINAL")
if EXE:
    EXE = str(Path(EXE).resolve())


@unittest.skipUnless(EXE, "Set GO_TERMINAL to a freshly compiled native worker")
class NativeTerminal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ws = self.root / "files/1"
        self.ws.mkdir(parents=True)
        (self.root / "files/2").mkdir()
        (self.root / "files/2/other.txt").write_text("OTHER")
        (self.root / "secret.txt").write_text("PRIVATE")
        self.write("one.txt", "alpha\nomega\nalpha")
        self.write("空 格.md", "三\n五\n三\n三")
        self.write("sum.py", "s = 0\nfor i in range(6):\n    s += i\nprint('sum', s)\n")
        self.write("n.json", '{"items":[2,3]}')
        self.write("t.csv", "x,y\n5,1\n7,2\n")
        self.db = sqlite3.connect(self.root / "go.db")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,
                state TEXT,output TEXT DEFAULT '');
            CREATE TABLE events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT);
        """)

    def write(self, name, data):
        (self.ws / name).write_bytes(data.encode())

    def add(self, text, sid=1, kind="terminal", state="running"):
        with self.db:
            return self.db.execute(
                "INSERT INTO jobs(sid,kind,text,state) VALUES(?,?,?,?)", (sid, kind, text, state)
            ).lastrowid

    def result(self, jid):
        return self.db.execute("SELECT state,output FROM jobs WHERE id=?", (jid,)).fetchone()

    def launch(self, jid, code=0):
        proc = subprocess.run(
            [EXE, str(jid)],
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=16,
        )
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (code, b"", b""))

    def command(self, text, ok=True, sid=1):
        jid = self.add(text, sid)
        self.launch(jid)
        state, output = self.result(jid)
        self.assertEqual(state, "done" if ok else "failed", (text, output))
        event = self.db.execute(
            "SELECT sid,kind,text FROM events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(event[0:2], (sid, "result" if ok else "error"))
        self.assertIn("#" + str(jid) + " ", event[2])
        self.assertNotIn("PRIVATE", output + event[2])
        return output

    def test_workspace(self):
        self.assertEqual(self.command("pwd"), "工作区 /1")
        self.assertIn("空 格.md", self.command("ls"))
        self.assertNotIn("other.txt", self.command("ls"))
        self.assertIn("5 个", self.command("du"))
        self.assertEqual(self.command("cat other.txt", sid=2), "OTHER")
        self.assertIn("为空", self.command("ls", sid=7))
        self.assertFalse((self.root / "files/7").exists())
        for text in ("date", "uptime", "df", "free", "sample 1", "help"):
            self.assertTrue(self.command(text))

    def test_text(self):
        self.assertEqual(self.command('cat "空 格.md" | sort | uniq | wc -l'), "2")
        self.assertEqual(self.command("head -n 1 one.txt"), "alpha")
        self.assertEqual(self.command("tail -n 2 one.txt | head -n 1"), "omega")
        self.assertEqual(self.command("cat one.txt | grep alpha | wc -l"), "2")
        self.assertEqual(self.command("cat one.txt | grep missing | wc -l"), "0")
        self.assertEqual(self.command("grep 三 | wc -l"), "3")
        data = (self.ws / "空 格.md").read_bytes()
        self.assertEqual(self.command('wc -c "空 格.md"'), str(len(data)))
        self.assertEqual(self.command('wc -m "空 格.md"'), str(len(data.decode())))
        self.assertEqual(self.command('sha256 "空 格.md"'), hashlib.sha256(data).hexdigest())
        self.write("long.md", "🐱" * 12000)
        self.assertIn("输出已截断", self.command("cat long.md"))
        self.write("long.md", "a" * 48001)
        self.command("head long.md", False)

    def test_unsafe_commands(self):
        for line in (
            "cat ../secret.txt",
            "cat ../2/other.txt",
            "cat /tmp/one.txt",
            "cat .hidden.txt",
            "cat x.cfg",
            "cat .",
            "cat /proc/self/status",
            "cat other.txt",
            "ls;date",
            "ls && help",
            "ls | sh",
            "ls | | wc",
            "cat one.txt > x.txt",
            "ls $(pwd)",
            "ls | cat ../secret.txt",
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
            "ls\0oops",
            "cat 'one.txt",
            "calc 1/0",
            "calc (",
            "calc " + "(" * 50 + "1" + ")" * 50,
        ):
            with self.subTest(line=line):
                self.command(line, False)
        self.command("ls", False, sid="../")
        self.assertFalse((self.ws / "x.txt").exists())

    def test_filesystem_boundaries(self):
        os.link(self.root / "secret.txt", self.ws / "alias.txt")
        (self.ws / "link.txt").symlink_to(self.root / "secret.txt")
        os.mkfifo(self.ws / "pipe.txt")
        (self.root / "files/3").symlink_to(self.root / "files/2", target_is_directory=True)
        for name in ("alias.txt", "link.txt", "pipe.txt"):
            self.assertNotIn(name, self.command("ls"))
            self.command("cat " + name, False)
        self.command("ls", False, sid=3)
        (self.ws / "invalid.txt").write_bytes(b"\xff")
        self.command("cat invalid.txt", False)
        (self.ws / "invalid.txt").write_bytes(b"A\0B")
        self.command("cat invalid.txt", False)

    def test_structured_data(self):
        self.assertIn("0 项失败", self.command("check"))
        self.assertEqual(json.loads(self.command("json n.json")), {"items": [2, 3]})
        self.assertIn("均值 6", self.command("cat t.csv | csv"))
        self.write("quoted.csv", 'a,b\r\n"x,y",7\r\n"two\nlines",9\r\n')
        self.assertIn("均值 8", self.command("csv quoted.csv"))
        self.write("bad.csv", "x,y\n5")
        self.command("check bad.csv", False)
        for data in ('{"bad":NaN}', "{", "01", "[1.]", "[" + "]" * 2, "[" * 30 + "0" + "]" * 30):
            self.write("bad.json", data)
            self.command("json bad.json", False)
        self.write("large.json", '{"n":123456789012345678901234}')
        self.assertEqual(json.loads(self.command("json large.json"))["n"], 123456789012345678901234)

    def test_arithmetic_and_syntax(self):
        for cmd, result in (
            ("run sum.py", "sum 15"),
            ("calc round(sqrt(64)*pi, 2)", "25.13"),
            ("calc (8+5)**2", "169"),
            ("calc 2**3**2", "512"),
            ("calc -5//2", "-3"),
            ("calc -7%3", "2"),
            ("calc abs(-3)+max(4,6)", "9"),
        ):
            self.assertEqual(self.command(cmd), result)
        self.write("conditional.py", "for n in range(6):\n if n%2==1: print(n)")
        self.assertEqual(self.command("run conditional.py"), "1\n3\n5")
        self.write("syntax.py", "open('probe.txt', 'w').write('changed')")
        self.assertIn("通过", self.command("check syntax.py"))
        self.assertFalse((self.root / "probe.txt").exists())
        self.write("bad.py", "def wrong")
        self.assertIn("bad.py", self.command("check", False))
        self.assertNotIn("sum 15", repr(self.db.execute("SELECT text FROM events").fetchall()))

    def test_arbitrary_scripts_never_execute(self):
        for code in (
            "import os",
            "print(open('secret.txt'))",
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
            "if 0: import os",
        ):
            self.write("reject.py", code)
            with self.subTest(code=code):
                self.command("run reject.py", False)

    def test_job_identity(self):
        for kind, state in (
            ("chat", "running"),
            ("terminal", "review"),
            ("terminal", "cancelled"),
            ("terminal", "queued"),
        ):
            jid = self.add("pwd", kind=kind, state=state)
            self.launch(jid)
            self.assertEqual(self.result(jid), (state, ""))
        self.launch(999)
        self.launch("1;ls", 64)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.command("pwd")
        self.launch(5)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_progress_cancellation_wins(self):
        jid = self.add("sample 5")
        with subprocess.Popen([EXE, str(jid)], cwd=self.root) as child:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not self.result(jid)[1]:
                time.sleep(0.03)
            previous = self.result(jid)[1]
            self.assertTrue(previous)
            with self.db:
                self.db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (jid,))
            self.assertEqual(child.wait(timeout=4), 0)
        self.assertEqual(self.result(jid), ("cancelled", previous))
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
