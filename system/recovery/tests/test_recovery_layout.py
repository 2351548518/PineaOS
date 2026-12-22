"""Test the source allowlist and a standalone kit using a temporary manifest."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import package27
import restore_kernel27


class Layout(unittest.TestCase):
    def test_kit_resolves_local_and_standalone_sources(self):
        files = package27.sources()
        self.assertEqual(restore_kernel27.FW, ROOT.parent / "kernel/build/system27/firmware")
        self.assertEqual(package27.OUT / "firmware", restore_kernel27.FW)
        self.assertEqual(files["tools/kernel_audit26.py"], ROOT.parent / "kernel/tools/kernel_audit26.py")
        self.assertEqual(files["native/loop27.h"], ROOT.parents[1] / "desktop/PineaDesk/native/loop27.h")
        with tempfile.TemporaryDirectory() as folder:
            kit = Path(folder).resolve()
            for name, source in files.items():
                path = kit / name
                self.assertEqual(path.resolve().relative_to(kit).as_posix(), name)
                self.assertIn(path.suffix, {".md", ".py", ".sh", ".c", ".h"})
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(source.read_bytes())
            (kit / "SHA256.json").write_text("{}", encoding="ascii")
            namespace = runpy.run_path(str(kit / "tools/restore_kernel27.py"))
            self.assertEqual(namespace["FW"], kit / "build/system27/firmware")
            for key in ("MANIFEST", "KERNEL", "MARKERS"):
                self.assertEqual(getattr(restore_kernel27, key), namespace[key])
