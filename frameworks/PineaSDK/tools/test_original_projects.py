"""Exercise verification, isolation and private exports using synthetic tar files."""

import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import original_projects as projects


class OriginalProjectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backup = self.root / "_backups" / "test"
        self.backup.mkdir(parents=True)
        fake = patch.multiple(projects, BACKUP=self.backup, PROJECTS=self.root)
        fake.start()
        self.addCleanup(fake.stop)
        self.entries = {
            "maixapp/apps/camera": None,
            "maixapp/apps/camera/app.yaml": (
                b"id: camera\nname: Camera\nversion: 1.0.0\nicon: img/icon.json\nother: OMIT\n"
            ),
            "maixapp/apps/camera/img/icon.json": b'{"v":"1","w":12,"h":12,"layers":[]}',
            "maixapp/apps/camera/_file": b"sample",
            "maixapp/apps/camera2/other": b"other",
            "maixapp/apps/photos/app.yaml": b"unrelated",
        }
        self.pack()

    def pack(self):
        files = {}
        dest = self.backup / projects.ARCHIVE
        with tarfile.open(dest, mode="w:gz") as ar:
            for name, blob in self.entries.items():
                entry = tarfile.TarInfo(name)
                if blob is None:
                    entry.type = tarfile.DIRTYPE
                    files[name] = "dir"
                    ar.addfile(entry)
                else:
                    entry.size = len(blob)
                    files[name] = hashlib.sha256(blob).hexdigest()
                    ar.addfile(entry, io.BytesIO(blob))
        self.manifest = dict(
            files=files,
            length=dest.stat().st_size,
            sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),
        )

    def test_generate_only_new_projects(self):
        info = projects.verify(self.manifest, {"camera"})
        self.assertEqual(info["camera"]["files"], 3)
        self.assertEqual(projects.generate(self.manifest, info), 1)
        folder = self.root / "camera"
        meta = (folder / "reference/app.yaml").read_text(encoding="utf-8")
        self.assertNotIn("OMIT", meta)
        icon = folder / "reference/icon.json"
        self.assertEqual(json.loads(icon.read_bytes())["w"], 12)
        self.assertFalse((folder / "_file").exists())
        (folder / "README.md").write_bytes(b"local edits")
        self.assertEqual(projects.generate(self.manifest, info), 0)
        self.assertEqual((folder / "README.md").read_bytes(), b"local edits")

    def test_export_is_private_and_scoped(self):
        out = projects.export(self.manifest, "camera")
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(out.parent.stat().st_mode), 0o700)
        with tarfile.open(out) as ar:
            self.assertEqual(len(ar.getnames()), 4)
            for entry in ar:
                self.assertIn("camera", entry.name.split("/")[2:3])
                data = self.entries[entry.name]
                if data is not None:
                    self.assertEqual(ar.extractfile(entry).read(), data)

    def test_tamper_or_missing_file_rejected(self):
        self.manifest["files"]["maixapp/apps/camera/_file"] = "0" * 64
        with self.assertRaises(ValueError):
            projects.export(self.manifest, "camera")
        self.assertEqual(list(self.backup.parent.glob("original-*")), [])
        self.pack()
        self.manifest["files"]["maixapp/apps/camera/missing"] = "abc"
        with self.assertRaises(ValueError):
            projects.verify(self.manifest, {"camera"})
        self.pack()
        self.manifest["length"] -= 1
        with self.assertRaises(ValueError):
            projects.verify(self.manifest, {"camera"})

    def test_traversal_and_excluded_app_rejected(self):
        self.entries["maixapp/apps/camera/../bad"] = b"x"
        self.pack()
        with self.assertRaises(ValueError):
            projects.verify(self.manifest, {"camera"})
        for bad in ("camera/..", "photos", "../camera", "pinea_desk", "minicpm_go"):
            with self.assertRaises(ValueError):
                projects.export(self.manifest, bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
