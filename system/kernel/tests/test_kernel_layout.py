"""Public source layout and cgroup fragments. No private firmware or toolchain."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import kernel_audit
import kernel_bundle


class Layout(unittest.TestCase):
    def test_fragments_are_the_reviewed_configuration(self):
        for name, cpu in (("base", False), ("cpu", True)):
            config = ROOT / "config/linux-4.19.125" / f"cgroup-{name}.config"
            self.assertEqual(
                config.read_text("ascii").splitlines(), kernel_audit.fragment(cpu).splitlines()
            )

    def test_kernel_bundle_is_self_contained(self):
        self.assertEqual(kernel_bundle.PROJECT, ROOT)
        for relative in kernel_bundle.SOURCE_INPUTS:
            with self.subTest(relative=relative):
                path = ROOT / relative
                self.assertEqual(path.resolve(strict=True), path)
                self.assertTrue(path.is_file())
