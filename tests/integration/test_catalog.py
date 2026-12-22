"""Catalog changes must be safe for both the SDK and the flat agent package."""

from pathlib import Path
import runpy
import re
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
build = runpy.run_path(str(ROOT / "tools/build/models.py"))


class Catalog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        shutil.copytree(ROOT / "models/configs", self.folder / "configs")
        shutil.copyfile(ROOT / "models/manifest.toml", self.folder / "manifest.toml")

    def test_required_and_optional(self):
        _, groups = build["catalog"](self.folder)
        root = self.folder / "mock"
        for name, relative in groups["local"].items():
            if name != "intern":
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
        self.assertEqual(build["inventory"](root, self.folder), ([], ["intern"]))
        (root / groups["local"]["hand_landmarks"]).unlink()
        self.assertEqual(build["inventory"](root, self.folder)[0], ["hand_landmarks"])

    def test_invalid_entries(self):
        path = self.folder / "configs/gesture.toml"
        before = path.read_text("utf8")
        for key, value in [
            ("test", "../a.mud"),
            ("test", "/model.mud"),
            ("test", "test.txt"),
            ("yolo11s_face", "other.mud"),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                path.write_text(before + f'\n{key} = "{value}"\n', encoding="utf8")
                build["catalog"](self.folder)

    def test_no_missing_schedules(self):
        path = self.folder / "manifest.toml"
        text = path.read_text("utf8")
        for change in [
            re.sub(r"hand_ms = \d+", "hand_ms = 0", text),
            re.sub(r"hand_ms = \d+", "other_ms = 25", text),
            text.replace('"hand_landmarks"', '"missing"'),
        ]:
            path.write_text(change, encoding="utf8")
            with self.assertRaises(ValueError):
                build["catalog"](self.folder)
