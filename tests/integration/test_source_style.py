"""Portable and negative tests for the repository naming policy."""

import configparser
from pathlib import Path, PurePosixPath
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[2]
style = runpy.run_path(str(ROOT / "tools/quality/source_style.py"))


class SourceStyle(unittest.TestCase):
    def test_semantic_names(self):
        for name in (
            "o5_native.cpp",
            "camera_vo.cpp",
            "driver_i2c.rs",
            "test_sha256.py",
            "__init__.py",
            "send.test.cjs",
            "Makefile",
            "open_community.cmd",
        ):
            with self.subTest(name=name):
                self.assertTrue(style["valid_filename"](PurePosixPath(name)))

    def test_iteration_and_ambiguous_names(self):
        for name in (
            "replay54.py",
            "release_70.py",
            "deploy66g.sh",
            "powerV2.rs",
            "release__check.py",
            "tools/启动.cmd",
            "中文/util.py",
            "o5_01.cpp",
        ):
            with self.subTest(name=name):
                self.assertFalse(style["valid_filename"](PurePosixPath(name)))

    def test_non_source_and_intermediate_paths(self):
        for name in ("system/config/95-pinea-speaker.conf", "docs/o5_video.md", "docs/network.md"):
            self.assertTrue(style["valid_path"](PurePosixPath(name)))
        for name in (
            "docs/QA67.md",
            "src/pins29.json",
            "docs/说明.md",
            "script47.bash",
            "docs/space name.txt",
            "config/v32.alpha.toml",
            "other/95-pinea-speaker.conf",
        ):
            self.assertFalse(style["valid_path"](PurePosixPath(name)))
        moved = {"agent/MiniCPM_Go/native/ui53": "agent/MiniCPM_Go/native/ui"}
        old, new = next(iter(moved.items()))
        tracked = {new + "/main.rs"}
        resolve = style["lookup_path"]
        self.assertEqual(resolve(old + "/main.rs", {}, moved, tracked), new + "/main.rs")
        self.assertIsNone(resolve(old + "/not_a_module.rs", {}, moved, tracked))
        self.assertIsNone(resolve(old + "/../Makefile", {}, moved, tracked))

        self.assertIsNone(resolve(old + "/MAIN.rs", {}, moved, tracked))
        self.assertIsNone(resolve(old + "/main.rs", {}, moved, set()))

    def test_links_to_repository_sources(self):
        links = style["documentation_links"]
        doc = PurePosixPath("docs/work.md")
        tracked = {"tools/run.py"}
        text = "[local](../tools/run.py#main) [reference](../../reference/help.md) [remote](https://example.org/src.cpp)"
        self.assertFalse(list(links(doc, text, tracked)))
        for file in ("Run.py", "gone.md", "old.hpp"):
            self.assertTrue(list(links(doc, f"[old](../tools/{file})", tracked)))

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

    def test_directories_and_version_terms(self):
        valid = style["valid_directory"]
        for path in (
            "desktop/PineaDesk",
            "hardware/ax630c",
            "apps/yolo11_seg",
            "hardware/driver_i2c",
            "agent/MiniCPM_Go/native/ui",
            "system/kernel/config/linux-4.19.125",
        ):
            with self.subTest(path=path):
                self.assertTrue(valid(PurePosixPath(path)))
        for path in (
            "agent/MiniCPM_Go/native/ui53",
            "src/ui53",
            "src/目录",
            "drivers/new57",
            "tools/release_v3",
            "system/config/v2",
        ):
            with self.subTest(path=path):
                self.assertFalse(valid(PurePosixPath(path)))

    def test_static_imports_and_configs(self):
        self.assertIn(
            "module shadows Python standard library",
            style["issues"](PurePosixPath("selectors.py"), b""),
        )
        parse = style["validate_config"]
        for filename, data in (
            ("a.json", b'{"a":1,"a":2}'),
            ("b.json", b"[NaN]"),
            ("c.toml", b"k=1\nk=2\n"),
        ):
            with self.subTest(path=filename), self.assertRaises(ValueError):
                parse(PurePosixPath(filename), data)

    def test_local_includes_are_case_sensitive(self):
        check = style["native_includes"]
        files = {"src/data.hpp", "src/view.rs"}
        self.assertFalse(list(check(PurePosixPath("src/lib.c"), b'#include "data.hpp"', files)))
        self.assertFalse(list(check(PurePosixPath("src/main.rs"), b'#[path = "view.rs"]', files)))
        self.assertTrue(list(check(PurePosixPath("src/lib.c"), b'#include "Data.hpp"', files)))
        self.assertTrue(list(check(PurePosixPath("src/main.rs"), b'include!("gone.rs");', files)))

    def test_editorconfig_matches_checkout(self):
        editor = configparser.ConfigParser()
        text = (ROOT / ".editorconfig").read_text(encoding="utf-8")
        editor.read_string("[metadata]\n" + text)
        self.assertTrue(editor["metadata"].getboolean("root"))
        common = editor["*"]
        self.assertEqual(common["charset"], "utf-8")
        self.assertTrue(common.getboolean("trim_trailing_whitespace"))
        self.assertTrue(common.getboolean("insert_final_newline"))
        self.assertEqual(common["indent_style"], "space")
        self.assertEqual(editor["Makefile"]["indent_style"], "tab")
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        self.assertIn("* text=auto eol=" + common["end_of_line"], attributes)
        for suffix in ("cmd", "bat"):
            self.assertIn(
                f"*.{suffix} text eol=" + editor["*.{bat,cmd}"]["end_of_line"], attributes
            )
