"""Check rootfs cache generation without importing anything from the image."""

import importlib.util
import marshal
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
try:
    import runtime_cache as cache
finally:
    sys.path.pop(0)


class RuntimeCacheTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.interpreter = self.root / "usr/local/bin" / cache.VERSION
        self.interpreter.parent.mkdir(parents=True)
        shutil.copyfile(sys.executable, self.interpreter)
        self.lib = self.root / cache.LIBRARY
        for package in cache.PACKAGES:
            folder = self.lib / package
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "__init__.py").write_text("raise RuntimeError('do not import')\n")
        self.sample = self.lib / "__init__.py"
        self.bytecode = Path(importlib.util.cache_from_source(str(self.sample)))

    def test_missing_then_idempotent(self):
        with self.assertRaises(FileNotFoundError):
            cache.prepare(self.root)
        self.assertFalse(self.bytecode.parent.exists())
        self.assertEqual(cache.prepare(self.root, fill=True), (3, 3))
        self.assertEqual(cache.prepare(self.root), (3, 0))
        code = marshal.loads(self.bytecode.read_bytes()[16:])
        self.assertEqual(code.co_filename, "/" + self.sample.relative_to(self.root).as_posix())
        original = self.bytecode.stat().st_mtime_ns
        self.assertEqual(cache.prepare(self.root, fill=True), (3, 0))
        self.assertEqual(self.bytecode.stat().st_mtime_ns, original)

    def test_ignores_unrelated_packages_and_app_code(self):
        for folder in ("site-packages/extra", "tests", "dist-packages", "idlelib"):
            source = self.lib / folder / "private.py"
            source.parent.mkdir(parents=True)
            source.write_text("not valid Python")
        self.assertEqual(cache.prepare(self.root, fill=True), (3, 3))

    def test_mismatched_interpreter(self):
        self.interpreter.write_bytes(b"different build")
        with self.assertRaisesRegex(ValueError, "Interpreter differs"):
            cache.prepare(self.root, fill=True)
        self.assertFalse(self.bytecode.parent.exists())

    def test_stale_or_truncated_cache_is_never_replaced(self):
        cache.prepare(self.root, fill=True)
        self.sample.write_text("pass\n")
        for content in (self.bytecode.read_bytes(), b"invalid"):
            self.bytecode.write_bytes(content)
            with self.assertRaisesRegex(ValueError, "Stale"):
                cache.prepare(self.root, fill=True)
            self.assertEqual(self.bytecode.read_bytes(), content)

    def test_reject_live_root_and_upward_paths(self):
        for path in (Path(self.root.anchor), self.lib / ".."):
            with self.assertRaises(ValueError):
                cache.prepare(path, fill=True)

    def test_symlinked_cache_directory(self):
        target = self.root / "unrelated"
        target.mkdir()
        try:
            self.bytecode.parent.symlink_to(target, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("Host cannot create symlinks")
        with self.assertRaises(ValueError):
            cache.prepare(self.root, fill=True)
        self.assertFalse(list(target.iterdir()))


if __name__ == "__main__":
    unittest.main()
