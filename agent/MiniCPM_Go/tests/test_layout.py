"""Host layout tests use isolated, synthetic sources only. No device or network."""

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import layout
finally:
    sys.path.pop(0)


class Layout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.data = {}
        for index, name in enumerate(layout.FILES):
            content = (
                f"VALUE = {index}\r\n".encode() if name.endswith(".py") else bytes([0, 255, index])
            )
            self.data[name] = content
            (self.app / name).write_bytes(content)

    def assertUnchanged(self):
        actual = {name: path.read_bytes() for name, path in layout.inventory(self.root).items()}
        self.assertEqual(actual, self.data)

    def test_sources_have_single_owners_and_siblings(self):
        self.assertEqual(len(layout.FILES), sum(map(len, layout.GROUPS.values())))
        for module, asset in (
            ("main.py", "startup.png"),
            ("protocol.py", "voice.wav"),
            ("companion54.py", "companion54.rgbz"),
            ("buddy_cat.py", "buddy_cat.rgbz"),
            ("extensions.py", "community.json"),
            ("node_plugins.py", "node_host.mjs"),
            ("node_plugins.py", "node_bundle.zip"),
            ("background.py", "gesture_runner.py"),
        ):
            self.assertEqual(layout.FILES[module], layout.FILES[asset])
        self.assertEqual(layout.FILES["main.py"], "")
        self.assertIn("sequence.py", layout.FILES)
        self.assertIn("run_receipt.py", layout.FILES)

    def test_migration_and_undo_are_idempotent_and_byte_exact(self):
        count = sum(bool(group) for group in layout.FILES.values())
        self.assertEqual(layout.migrate(self.root), count)
        self.assertEqual(layout.migrate(self.root), 0)
        self.assertUnchanged()
        for name, group in layout.FILES.items():
            src = layout.source_path(self.root, "app/" + name)
            self.assertEqual(src, self.app / group / layout.source_name(name))
            self.assertEqual(layout.source_path(self.root, Path("app") / name), src)
            if group:
                self.assertFalse((self.app / name).exists())
        self.assertEqual(layout.migrate(self.root, undo=True), count)
        self.assertEqual(layout.migrate(self.root, undo=True), 0)
        self.assertUnchanged()
        self.assertTrue(all((self.app / name).is_file() for name in layout.FILES))

    def test_flat_and_grouped_release_match_and_exclude_unrelated_files(self):
        (self.app / ".private").write_bytes(b"fixture")
        (self.app / "libgoaudio.so").write_bytes(b"host-build")
        (self.app / "__pycache__").mkdir()
        (self.app / "__pycache__/extra.pyc").write_bytes(b"fixture")
        for name in ("flat", "grouped"):
            out = layout.flatten(self.root, self.root / "build" / name / "app")
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, self.data)
            with self.assertRaises(ValueError):
                layout.flatten(self.root, out)
            layout.migrate(self.root)
        with self.assertRaises(ValueError):
            layout.flatten(self.root, self.app / "nested")
        self.assertUnchanged()

    def test_windows_copy_fallback_checks_all_content(self):
        digests = {n: layout._digest(self.app / n) for n in self.data}
        out = self.root / "export"
        layout._copy_verified(self.app, out, digests)
        self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, self.data)
        with self.assertRaises(FileExistsError):
            layout._copy_verified(self.app, out, digests)
        digests["workspace54.py"] = b"mismatch"
        failed = self.root / "bad"
        with self.assertRaises(ValueError):
            layout._copy_verified(self.app, failed, digests)
        self.assertFalse(failed.exists())

    def test_invalid_and_ambiguous_paths_are_refused_before_any_move(self):
        self.assertEqual(
            layout.source_path(self.root, "native/main.cpp"), self.root / "native/main.cpp"
        )
        for bad in (
            "",
            "../app/main.py",
            "/app/main.py",
            "C:/app/main.py",
            r"app\..\ui.py",
            "app/other.py",
            "app/.private",
            "app/voice/live.py",
            "app/voice.wav:data",
        ):
            with self.assertRaises(ValueError, msg=bad):
                layout.source_path(self.root, bad)
        (self.app / "voice").mkdir()
        (self.app / "voice/live.py").write_text("# duplicate")
        with self.assertRaisesRegex(ValueError, "live.py"):
            layout.migrate(self.root)
        self.assertTrue((self.app / "workspace54.py").is_file())

    def test_unknown_module_or_partial_move_fails_closed(self):
        (self.app / "rogue.py").write_text("# unexpected")
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            layout.inventory(self.root)
        (self.app / "rogue.py").unlink()
        (self.app / "runtime").mkdir()
        (self.app / "workspace54.py").rename(self.app / "runtime/workspace.py")
        with self.assertRaisesRegex(ValueError, "Mixed"):
            layout.migrate(self.root)
        (self.app / "runtime/workspace.py").unlink()
        with self.assertRaisesRegex(ValueError, "workspace54.py"):
            layout.inventory(self.root)

    def test_linked_artifact_rejected_when_symlinks_available(self):
        asset = self.app / "startup.png"
        saved = self.root / "original.png"
        asset.rename(saved)
        try:
            asset.symlink_to(saved)
        except OSError:
            self.skipTest("Creating symlinks requires system permission")
        with self.assertRaisesRegex(ValueError, "symlink"):
            layout.migrate(self.root)
        self.assertEqual(saved.read_bytes(), self.data["startup.png"])

    def test_interrupted_migration_restores_all_files(self):
        rename = Path.rename

        def interrupt(src, dst):
            if src == self.app / "schema.py":
                raise OSError("injected I/O error")
            return rename(src, dst)

        with patch.object(Path, "rename", interrupt):
            with self.assertRaisesRegex(OSError, "injected"):
                layout.migrate(self.root)
        self.assertUnchanged()
        self.assertEqual(set(self.data), {p.name for p in self.app.iterdir()})

    def test_corrupt_stage_is_not_published(self):
        def broken_copy(src, dst):
            dst.write_bytes(b"truncated")

        with patch.object(layout.shutil, "copyfile", broken_copy):
            with self.assertRaisesRegex(ValueError, "Contents changed"):
                layout.flatten(self.root, self.root / "release")
        self.assertFalse((self.root / "release").exists())
        self.assertUnchanged()

    def test_host_run_supports_flat_imports_and_sibling_assets(self):
        layout.migrate(self.root)
        (self.root / "probe.py").write_text(
            "import sys, protocol\n"
            "from pathlib import Path\n"
            "print(Path(protocol.__file__).with_name('voice.wav').read_bytes().hex(), sys.argv[1:])\n",
            encoding="utf8",
        )
        buf = io.StringIO()
        with (
            patch.dict(sys.modules),
            patch.object(sys, "argv", ["layout.py"]),
            patch.object(sys, "path", sys.path[:]),
            contextlib.redirect_stdout(buf),
        ):
            sys.modules.pop("protocol", None)
            self.assertEqual(layout.main(["run", "probe.py", "--abc", "中文"], root=self.root), 0)
            layout.activate(self.root)
            self.assertEqual(sys.path.count(str(self.app / "voice")), 1)
        self.assertIn(self.data["voice.wav"].hex() + " ['--abc', '中文']", buf.getvalue())

    def test_host_check_and_pytest_arguments(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(layout.main(["check"], root=self.root), 0)
        layout.migrate(self.root)
        args = []
        fixture = types.SimpleNamespace(main=lambda argv: args.extend(argv) or 5)
        with patch.dict(sys.modules, pytest=fixture), patch.object(sys, "path", sys.path[:]):
            self.assertEqual(layout.main(["test", "-q", "tests/test_x.py"], root=self.root), 5)
            self.assertEqual(args, ["-q", "tests/test_x.py"])
            self.assertIn(str(self.app / "automation"), sys.path)


if __name__ == "__main__":
    unittest.main()
