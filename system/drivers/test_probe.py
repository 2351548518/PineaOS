"""Run the compiled probe only against synthetic local directories."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


class Probe(unittest.TestCase):
    def run_probe(self, *args, expected=0):
        command = [self.binary, *args]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=5)
        self.assertEqual(proc.returncode, expected, proc.stderr + proc.stdout)
        return proc.stdout

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_self_test(self):
        self.assertIn("PASS", self.run_probe("--self-test"))

    def test_simulated_root_and_no_data(self):
        raw = self.run_probe("--root", self.root, "--strict", expected=1)
        rows = [line.split("\t") for line in raw.splitlines()[:-1]]
        self.assertEqual(len({row[0] for row in rows}), len(rows))
        self.assertGreater(len(rows), 0)
        for _, state, name in rows:
            self.assertEqual(state, "missing")
            self.assertTrue(name.startswith(("/dev/", "/proc/ax_proc/", "/sys/")))
            path = self.root / name[1:]
            self.assertEqual(path.resolve(), path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic-value-do-not-print")
        actual = self.run_probe("--root", self.root, "--strict")
        self.assertIn(f"present={len(rows)} missing=0 unknown=0", actual)
        self.assertNotIn("synthetic-value", actual)
        (self.root / "dev/fb0").unlink()
        self.assertIn("missing=1 unknown=0", self.run_probe("--root", self.root))

    def test_invalid_root_never_falls_through(self):
        self.run_probe("--root", self.root / "absent", expected=2)
        self.run_probe("--root", "", expected=2)
        self.run_probe("--root", self.root.anchor, expected=2)
        self.run_probe("--root", expected=2)
        self.run_probe("--self-test", "--strict", expected=2)

    def test_non_directory_is_not_reported_as_missing(self):
        (self.root / "dev").touch()
        result = self.run_probe("--root", self.root, expected=2)
        self.assertIn("display\tunknown\t/dev/fb0", result)

    @unittest.skipIf(os.name == "nt", "Creating a symlink may require Windows Developer Mode")
    def test_no_following_fixture_links(self):
        (self.root / "fake").mkdir()
        (self.root / "fake/fb0").touch()
        (self.root / "dev").symlink_to(self.root / "fake", target_is_directory=True)
        result = self.run_probe("--root", self.root, expected=2)
        self.assertIn("display\tunknown\t/dev/fb0", result)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Use test_probe.py PATH_TO_COMPILED_PROBE")
    Probe.binary = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
