"""Only inert, temporary inputs and the three checked-in board skills."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
from unittest.mock import patch
import agent_skills as skills
import agent_context as ctx

ROOT = Path(__file__).resolve().parents[1]


class Bundle(unittest.TestCase):
    def test_packages_are_the_source_for_ui_and_tools(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(ctx, "DATA", Path(tmp)),
            patch.object(ctx, "UI", Path(tmp) / "ui"),
        ):
            for name in skills.BUILTINS:
                folder = ROOT / "skills" / name
                doc = (folder / "SKILL.md").read_text("utf8").strip()
                self.assertTrue(doc.endswith(ctx.slash(1, "/" + name)["text"]))
                body = ctx.model_tool(1, "go_skill", {"op": "load", "name": name})["text"]
                self.assertTrue(doc.endswith(body))
                self.assertEqual(ctx.local_command(1, "查看技能 " + name), body)
                refs = ctx.local_command(1, "查看参考 " + name).splitlines()
                self.assertTrue(refs)
                for ref in refs:
                    self.assertEqual(
                        ctx.local_command(1, "查看参考 " + name + " " + ref),
                        (folder / ref).read_text("utf8"),
                    )

    def test_pack_non_executable_zip(self):
        with patch.object(sys, "path", [str(ROOT / "tools")] + sys.path):
            from pack_skill import pack
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "check-space"
            source.mkdir()
            doc = ROOT / "examples" / "skills" / source.name / "SKILL.md"
            (source / doc.name).write_bytes(doc.read_bytes())
            self.assertEqual(pack(source, root / "ok.zip"), 1)
            with self.assertRaises(FileExistsError):
                pack(source, root / "ok.zip")
            (source / "script.py").write_text("pass")
            with self.assertRaises(ValueError):
                pack(source, root / "reject.zip")
            self.assertFalse((root / "reject.zip").exists())
