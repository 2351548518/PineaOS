"""Offline package reader tests. No network, model, external executables or real user data."""

import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import skill_packages as p


def skill(name="demo", extra="", body="hello $0"):
    return "---\nname: " + name + "\ndescription: 'Say hello'\n" + extra + "---\n\n" + body


def archive(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as pack:
        for path, value in files.items():
            pack.writestr(path, value)
    return stream.getvalue()


class Packages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)

    def put(self, path="skills/demo/SKILL.md", value=None):
        dest = self.data / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((skill() if value is None else value).encode())
        return dest

    def test_session_scope(self):
        self.put()
        self.put("projects/1/.claude/skills/demo/SKILL.md", skill(body="session"))
        self.put("projects/2/.agents/skills/test/SKILL.md", skill("test"))
        listing = p.discover(self.data, 1)
        self.assertEqual(len(listing), 1)
        self.assertNotIn("text", listing[0])
        self.assertEqual(p.load(self.data, 1, "demo")["text"], "session")
        self.assertEqual(p.load(self.data, 2, "demo")["text"], "hello $0")
        self.assertEqual(len(p.discover(self.data, "2")), 2)
        with self.assertRaises(ValueError):
            p.load(self.data, "1", "test")
        for sid in ("0", "1/..", "abc", "", None):
            with self.assertRaises(ValueError):
                p.discover(self.data, sid)

    def test_manual_and_model_flags(self):
        for manual, auto in (("off", "1"), ("on", "no"), ("true", "yes"), ("false", "false")):
            self.put(
                value=skill(extra=f"user-invocable: {manual}\ndisable-model-invocation: {auto}\n")
            )
            row = p.discover(self.data, 1)[0]
            self.assertEqual(row["user_invocable"], manual in ("on", "true"))
            self.assertEqual(row["disable_model_invocation"], auto in ("1", "yes"))
        for extra in (
            "disableModelInvocation: true",
            "user-invocable: maybe",
            "user-invocable: false\nuser-invocable: true",
            "<<: *merge",
        ):
            self.put(value=skill(extra=extra + "\n"))
            self.assertFalse(p.discover(self.data, 1))
            with self.assertRaises(ValueError):
                p.load(self.data, 1, "demo")

    def test_dsh_yaml_and_static_text(self):
        raw = """---
# dsh-go:managed
name: demo
description: >-
  Check status
  on the board.
argument-hint: "[host]" # sample
allowed-tools: Bash(*)
hooks:
  Stop:
    - command: this-does-not-run
metadata:
  version: 2
whenToUse: 'status # request'
disable-model-invocation: True
---
$ARGUMENTS
"""
        self.put(value="\ufeff" + raw.replace("\n", "\r\n"))
        self.put("skills/demo/scripts/anything.py", "raise RuntimeError('never run')")
        row = p.load(self.data, 1, "demo")
        self.assertEqual(row["description"], "Check status on the board.")
        self.assertEqual(row["argument_hint"], "[host]")
        self.assertEqual(row["when_to_use"], "status # request")
        self.assertNotIn("allowed-tools", row)
        self.assertNotIn("hooks", row)
        self.assertTrue(row["disable_model_invocation"])
        self.assertTrue(row["user_invocable"])
        self.assertEqual(row["text"], "$ARGUMENTS")
        self.assertEqual(p.load(self.data, 1, "demo", "$(date)")["text"], "$(date)")

    def test_claude_plain_text(self):
        self.put(".claude/skills/demo/SKILL.md", "# Title\nText")
        self.assertEqual(p.discover(self.data, 1)[0]["description"], "Title")
        self.put(".claude/skills/demo/SKILL.md", "---\nuser-invocable: false\n---\n# Summary")
        self.assertFalse(p.discover(self.data, 1)[0]["user_invocable"])
        self.assertEqual(p.load(self.data, 1, "demo")["description"], "Summary")

    def test_invalid_documents(self):
        for document in (
            skill("other"),
            skill(body="X" * 65537),
            skill(extra="!!foo\n"),
            "---\nname: demo\nbody",
            skill(extra="compatibility: " + "x" * 501 + "\n"),
        ):
            self.put(value=document)
            with self.assertRaises(ValueError):
                p.load(self.data, 1, "demo")
        for name in ("-test", "A B", "a/b", "../demo", "name--test", "a" * 65):
            with self.assertRaises(ValueError):
                p.load(self.data, 1, name)

    def test_arguments(self):
        self.assertIsNone(p.slash("请使用 /demo"))
        self.assertEqual(p.slash(' /demo "中文 参数" end '), ("demo", '"中文 参数" end'))
        self.assertEqual(p.render("$0/$ARGUMENTS[1]/$2", '"中文 参数" end'), "中文 参数/end/$2")
        self.assertEqual(p.render("$0 $ARGUMENTS", "'$ARGUMENTS'"), "$ARGUMENTS '$ARGUMENTS'")
        self.assertEqual(p.render(r"\$1 $0", "hello"), "$1 hello")
        self.assertEqual(
            p.render("no placeholders", "hello"), "no placeholders\n\nARGUMENTS: hello"
        )
        with self.assertRaises(ValueError):
            p.render("$0 " * 1000, "a" * 1000)
        with self.assertRaises(ValueError):
            p.render("$0", "'unclosed")
        for text in ("/../demo", "/x/y", "/demo\nnext", "/demo " + "a" * 2049):
            with self.assertRaises(ValueError):
                p.slash(text)

    def test_reference_allowlist(self):
        self.put()
        self.put("skills/demo/references/test/notes.txt", "笔记")
        self.put("skills/demo/references/run.sh", "not text extension")
        self.put("skills/demo/references/big.txt", "x" * 65537)
        ref = "references/test/notes.txt"
        self.assertEqual(p.load(self.data, 1, "demo")["references"], [ref])
        self.assertEqual(p.read_reference(self.data, 1, "demo", ref), "笔记")
        for rel in (
            "references/../SKILL.md",
            "references/.env",
            "references/secret.py",
            "references/run.sh",
            "C:\\file.txt",
            "references/big.txt",
            "/etc/passwd",
            "scripts/x.md",
        ):
            with self.assertRaises(ValueError):
                p.read_reference(self.data, 1, "demo", rel)

    def test_links(self):
        target = self.put("other/SKILL.md")
        pkg = self.data / "skills/demo"
        pkg.mkdir(parents=True)
        alias = pkg / "SKILL.md"
        os.link(target, alias)
        with self.assertRaises(ValueError):
            p.load(self.data, 1, "demo")
        alias.unlink()
        try:
            alias.symlink_to(target)
        except OSError:
            return  # Windows can deny symlink privileges.
        self.assertFalse(p.discover(self.data, 1))
        with self.assertRaises(ValueError):
            p.load(self.data, 1, "demo")
        alias.unlink()
        self.put()
        (pkg / "references").symlink_to(target.parent, target_is_directory=True)
        self.assertFalse(p.load(self.data, 1, "demo")["references"])

    def test_zip(self):
        data = archive({"demo/SKILL.md": skill(), "demo/references/notes.md": "guide"})
        self.assertEqual(p.import_zip(self.data, 1, data)["name"], "demo")
        self.assertFalse(p.discover(self.data, 2))
        self.assertEqual(p.read_reference(self.data, 1, "demo", "references/notes.md"), "guide")
        with self.assertRaises(ValueError):
            p.import_zip(self.data, 1, data)
        inbox = self.data / "inbox"
        inbox.mkdir()
        (inbox / "new.zip").write_bytes(archive({"SKILL.md": skill("second")}))
        p.import_zip(self.data, 1, "new.zip", project=False)
        self.assertEqual(p.load(self.data, 2, "second")["text"], "hello $0")
        with self.assertRaises(ValueError):
            p.import_zip(self.data, 2, "../new.zip")

    def test_untrusted_zip(self):
        link = zipfile.ZipInfo("references/link.md")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for key in (
            "../x",
            "/x",
            "scripts/test.sh",
            r"references\x.md",
            "references/../x.md",
            "SKILL.MD",
            "bad/SKILL.md",
            link,
        ):
            data = archive({"SKILL.md": skill(), key: "other"}).replace(
                b"references/x.md", rb"references\x.md"
            )
            with self.assertRaises(ValueError):
                p.import_zip(self.data, 1, data)
        with self.assertRaises(ValueError):
            p.import_zip(self.data, 1, b"bad zip")
        with self.assertRaises(ValueError):
            p.import_zip(self.data, 1, archive({"SKILL.md": "x" * 65537}))
        self.assertFalse(list(self.data.iterdir()))


if __name__ == "__main__":
    unittest.main()
