"""Mutation tests for the offline component index."""

from pathlib import Path
import runpy
import tomllib
import unittest

HERE = Path(__file__).resolve().parent
CHECK = runpy.run_path(str(HERE / "check.py"))["check"]


class Inventory(unittest.TestCase):
    def setUp(self):
        self.data = tomllib.loads((HERE / "manifest.toml").read_text("utf8"))

    def test_public_inputs(self):
        self.assertIn("CI pins", CHECK(HERE.parent, self.data))

    def test_ci_drift(self):
        self.data["python"]["Pillow"]["ci"] = "0"
        self.assertRaisesRegex(ValueError, "pins", CHECK, HERE.parent, self.data)

    def test_missing_consumer(self):
        self.data["component"]["curl"]["evidence"][1] = "missing-header-test"
        self.assertRaisesRegex(ValueError, "review use", CHECK, HERE.parent, self.data)

    def test_changed_generated_data(self):
        self.data["generated"]["apps/settings/src/menu_masks.bin"]["sha256"] = "0" * 64
        self.assertRaisesRegex(ValueError, "generator", CHECK, HERE.parent, self.data)

    def test_reject_outside_paths(self):
        self.data["local"]["voice"] = ["../voice.wav"]
        self.assertRaisesRegex(ValueError, "repository path", CHECK, HERE.parent, self.data)

    def test_duplicate_inputs(self):
        self.data["local"]["pet"].extend(self.data["local"]["voice"])
        self.assertRaisesRegex(ValueError, "duplicate", CHECK, HERE.parent, self.data)


if __name__ == "__main__":
    unittest.main()
