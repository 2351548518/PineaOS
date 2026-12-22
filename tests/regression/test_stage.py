"""Offline tests of legacy exports and optional service images."""

import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
try:
    import stage
finally:
    sys.path.pop(0)


def elf(machine=183, flags=5):
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        b"\x7fELF\x02\x01\x01",
        3,
        machine,
        1,
        120,
        64,
        0,
        0,
        64,
        56,
        1,
        0,
        0,
        0,
    )
    segment = struct.pack("<IIQQQQQQ", 1, flags, 0, 0, 0, 124, 124, 4096)
    return header + segment + b"\x00" * 4


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.destination = self.folder / "stage"

    def test_old_layout_and_status_installer(self):
        tree = stage.build_tree()
        stage.export(self.destination, tree)
        units = tomllib.loads((ROOT / "system/units.toml").read_text("utf8"))
        expected = set(units["units"].values()) | set(units["historical"].values())
        expected.add(units["sockets"]["bt"])
        expected.update(
            p.relative_to(ROOT).as_posix() for p in (ROOT / "system/config").glob("*.conf")
        )
        layout = tomllib.loads((ROOT / "system/layout.toml").read_text("utf8"))
        self.assertSetEqual(set(layout["legacy"]), expected)
        for source, dest in layout["legacy"].items():
            self.assertEqual((self.destination / dest).read_bytes(), (ROOT / source).read_bytes())
        self.assertEqual(
            tree["desktop/PineaDesk/tools/session12.service"][0],
            (ROOT / units["units"]["desktop"]).read_bytes(),
        )
        self.assertNotEqual(
            tree["desktop/PineaDesk/tools/session12.service"],
            tree["desktop/PineaDesk/tools/pineadesk.service"],
        )
        status = self.destination / "services/o5-board-status"
        for name in (
            "pineacam-board-status.service",
            "install.sh",
            "configure.py",
            "board_status.py",
            "tool.json",
            "release_status.py",
        ):
            self.assertTrue((status / name).is_file())
        self.assertFalse((self.destination / "rootfs").exists())
        lines = tree["SHA256SUMS"][0].decode().splitlines()
        self.assertEqual(len(lines), len(tree) - 1)
        for line in lines:
            digest, name = line.split("  ")
            self.assertEqual(
                hashlib.sha256((self.destination / name).read_bytes()).hexdigest(), digest
            )

    def test_hardware_is_explicit_and_does_not_enable_sockets(self):
        for key in ("camera", "audio", "power"):
            (self.folder / ("pinea-" + key)).write_bytes(elf())
        tree = stage.build_tree(hardware=True, bin_dir=self.folder)
        self.destination.mkdir()
        stage.export(self.destination, tree)
        self.assertEqual(sum(p.startswith("rootfs/") for p in tree), 9)
        for key in ("camera", "audio", "power"):
            binary = "pinea-" + key
            self.assertEqual(tree["rootfs/usr/local/libexec/pinea/" + binary], (elf(), 0o755))
            for suffix in (".service", ".socket"):
                self.assertIn("rootfs/etc/systemd/system/" + binary + suffix, tree)
        self.assertFalse(any(".wants" in path for path in tree))

    def test_wrong_architecture_and_truncated_payloads_are_rejected(self):
        for data in (b"", elf(machine=62), elf(flags=4), elf()[:63], elf()[:-1]):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                stage.check_arm64(data, "sample")
        with self.assertRaises(ValueError):
            stage.build_tree(bin_dir=self.folder)
        with self.assertRaises(ValueError):
            stage.build_tree(hardware=True, bin_dir=self.folder)
        self.assertFalse(self.destination.exists())

    def test_existing_files_are_not_overwritten_and_verify_is_read_only(self):
        tree = stage.build_tree()
        stage.export(self.destination, tree)
        sample = self.destination / "services/o5-board-status/tool.json"
        sample.write_bytes(b"fixture")
        with self.assertRaisesRegex(ValueError, "nonempty"):
            stage.export(self.destination, tree)
        with self.assertRaisesRegex(ValueError, "content mismatch"):
            stage.verify_tree(self.destination, tree)
        self.assertEqual(sample.read_bytes(), b"fixture")

    def test_unexpected_files_and_unsafe_paths_are_rejected(self):
        tree = stage.build_tree()
        stage.export(self.destination, tree)
        (self.destination / "other").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected staged path"):
            stage.verify_tree(self.destination, tree)
        for invalid in ("../file", "/abs", "x/../file", "dir//file", r"C:\temp", "name:stream"):
            with self.assertRaises(ValueError):
                stage.relative(invalid)

    def test_symlink_parent_cannot_redirect_an_export(self):
        actual = self.folder / "safe"
        actual.mkdir()
        try:
            self.destination.symlink_to(actual, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("Cannot create symlinks under this account")
        with self.assertRaises(ValueError):
            stage.export(self.destination / "child", stage.build_tree())
        self.assertFalse(list(actual.iterdir()))


if __name__ == "__main__":
    unittest.main()
