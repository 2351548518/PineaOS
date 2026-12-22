"""Portable and negative tests for the repository naming policy."""

from pathlib import Path, PurePosixPath
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[2]
style = runpy.run_path(str(ROOT / "tools/quality/source_style.py"))


class SourceStyle(unittest.TestCase):
    def test_semantic_names(self):
        for name in ("o5_native.cpp", "camera_vo.cpp", "driver_i2c.rs", "test_sha256.py",
                     "__init__.py", "send.test.cjs", "Makefile", "open_community.cmd"):
            with self.subTest(name=name):
                self.assertTrue(style["valid_filename"](PurePosixPath(name)))

    def test_iteration_and_ambiguous_names(self):
        for name in ("replay54.py", "release_70.py", "deploy66g.sh", "powerV2.rs",
                     "release__check.py", "tools/启动.cmd", "中文/util.py", "o5_01.cpp"):
            with self.subTest(name=name):
                self.assertFalse(style["valid_filename"](PurePosixPath(name)))

    def test_whitespace(self):
        check = style["issues"]
        self.assertFalse(list(check(PurePosixPath("Makefile"), b"all:\n\techo ok\n")))
        self.assertFalse(list(check(PurePosixPath("boot.cmd"), b"@echo off\r\n")))
        for data in (b"\xef\xbb\xbf\n", b"\tpass\n", b"x  \n", b"x", b"\xff\n", b"\r\n"):
            with self.subTest(data=data):
                self.assertTrue(list(check(PurePosixPath("x.py"), data)))

    def test_migration_path_validation(self):
        check = style["validate_names"]
        self.assertFalse(list(check({"run15.py": "run.py"}, {"run.py"})))
        for old in ("../run.py", "/run.py", "C:/run.py", "run.py"):
            with self.subTest(old=old):
                self.assertTrue(list(check({old: "run.py"}, {"run.py"})))
        self.assertTrue(list(check({"start.py": "run.py"}, set())))
        self.assertTrue(list(check({"a.py": "run.py", "b.py": "run.py"}, {"run.py"})))

    def test_frozen_suite_map(self):
        tests = ROOT / "agent/MiniCPM_Go/tests"
        lookup = runpy.run_path(str(tests / "suite_names.py"))
        for identifier in lookup["MODULES"]:
            with self.subTest(identifier=identifier):
                self.assertTrue((tests / lookup["suite_file"](identifier)).is_file())
        with self.assertRaises(KeyError):
            lookup["suite_file"]("../example")
