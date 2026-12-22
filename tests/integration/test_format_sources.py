"""Formatting scopes and byte-sensitive source checks, without external tools."""

import hashlib
from pathlib import Path, PurePosixPath
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
formats = runpy.run_path(str(ROOT / "tools/quality/format_sources.py"))


class SourceFormats(unittest.TestCase):
    def test_tool_assignment(self):
        for path, expected in {
            "camera.py": "ruff",
            "app.rs": "rustfmt",
            "ui.hpp": "clang-format",
            "test.cjs": "prettier",
            "services/PineaNetwork/system/61-pinea-dns": "shfmt",
            "Makefile": "layout",
            "start.cmd": "layout",
        }.items():
            with self.subTest(path=path):
                self.assertEqual(formats["formatter"](PurePosixPath(path)), expected)

    def test_check_mode_has_no_write_flags(self):
        for tool, flag in {
            "ruff": "--check",
            "rustfmt": "--check",
            "clang-format": "--dry-run",
            "prettier": "--check",
            "shfmt": "-d",
        }.items():
            self.assertIn(flag, formats["commands"](False)[tool])
            self.assertNotIn(flag, formats["commands"](True)[tool])

    def test_exemptions_are_exact_paths_and_bytes(self):
        check = formats["protected_inputs"]
        digest = hashlib.sha256(b"pass\n").hexdigest()
        files = {"a.py", "b.py"}
        manifest = {"generated": {digest: ["a.py"]}, "pinned": {}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in files:
                (root / name).write_bytes(b"pass\n")
            self.assertEqual(check(manifest, files, root), {"a.py"})
            with self.assertRaises(ValueError):
                check(manifest, {"b.py"}, root)
            with self.assertRaises(ValueError):
                check(dict(manifest, pinned=manifest["generated"]), files, root)
            (root / "a.py").write_bytes(b"pass  \n")
            with self.assertRaises(ValueError):
                check(manifest, files, root)
