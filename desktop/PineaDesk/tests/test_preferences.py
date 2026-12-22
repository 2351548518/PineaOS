import sys, unittest, tempfile, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from preferences import read, save, valid


class Preferences(unittest.TestCase):
    def test_roundtrip_and_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / "options.json"
            self.assertIsNone(read(path))
            for t in (None, 0, 1, 2, 3):
                for mode in ("cold", "light", "full"):
                    self.assertTrue(save(t, mode, path))
                    self.assertEqual(read(path), dict(theme=t, mode=mode))
            self.assertFalse(save(4, "cold", path))
            self.assertFalse(save(True, "cold", path))
            self.assertFalse(save(None, "illegal", path))
            self.assertEqual(read(path), dict(theme=3, mode="full"))
            self.assertEqual(list(path.parent.iterdir()), [path])
            path.write_bytes(b"broken")
            self.assertIsNone(read(path))

    @unittest.skipUnless(os.name == "posix", "POSIX ownership")
    def test_link(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "item"
            self.assertTrue(save(None, "light", target))
            alias = target.with_name("options")
            alias.symlink_to(target)
            self.assertIsNone(read(alias))
            self.assertFalse(save(1, "full", alias))
            self.assertEqual(read(target)["mode"], "light")
