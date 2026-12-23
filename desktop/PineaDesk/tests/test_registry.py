import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from registry import list_apps


class RegistryTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / "apps"
        self.root.mkdir()
        self.info = self.root / "app.info"

    def install(self, app_id, entry="main.py"):
        directory = self.root / app_id
        directory.mkdir()
        if entry:
            (directory / entry).touch()
        return directory

    def read(self, body):
        self.info.write_text(body, encoding="utf-8-sig")
        return list_apps(self.root)

    def test_omni_shortcut_requires_both_clients_and_no_collision(self):
        icon = self.install("map_omni_cam2") / "icon.png"
        icon.touch()
        info = "[map_omni_cam2]\nname=Omni\nexec=main.py\nicon=icon.png\n"
        self.assertEqual(len(self.read(info)), 1)
        with patch("registry._has_both_clients", return_value=True):
            official, live = self.read(info)
            self.assertEqual(official["id"], "o5_harness")
            self.assertEqual(official["firmware_id"], live["id"])
            self.assertEqual(official["icon"], str(icon))
            self.assertFalse(official["managed"])
            self.assertEqual(live["name"], "实时对话")
            self.assertNotIn("firmware_id", live)
            self.assertFalse(live["icon"])
            self.install("o5_harness")
            collision = self.read(info + "[o5_harness]\nfirmware_id=camera\n")
            self.assertEqual(len(collision), 2)
            self.assertFalse(any("firmware_id" in item for item in collision))
            self.assertEqual(self.read(info.replace("main.py", "main.sh")), [])

    def test_real_layout_order_and_managed_flag(self):
        for key in ("zeta", "minicpm_go", "alpha", "benchmark", "camera", "settings"):
            self.install(key, {"settings": "settings", "camera": "main.sh"}.get(key, "main.py"))
        icon = self.root / "minicpm_go" / "icon.png"
        icon.touch()
        apps = self.read(
            "[basic]\nversion=1\n[zeta]\nname=Z\n[camera]\nexec=main.sh\n"
            "[settings]\nname=Settings\nname[zh]=设置\nicon=assets/settings.json\nexec=settings\n"
            "[alpha]\n[benchmark]\n[minicpm_go]\nname=MiniCPM Go\nname[zh]=MiniCPM Go\n"
            "version=0.4.1\nauthor=Dev\nicon=icon.png\ndesc=Text\ndesc[zh]=中文\nexec=main.py\n"
        )
        self.assertEqual(
            [a["id"] for a in apps],
            ["minicpm_go", "benchmark", "settings", "camera", "zeta", "alpha"],
        )
        self.assertEqual(
            apps[0], {"id": "minicpm_go", "name": "MiniCPM Go", "icon": str(icon), "managed": True}
        )
        self.assertEqual(apps[2]["name"], "设置")
        self.assertEqual([a["managed"] for a in apps], [True, True, False, False, False, False])

    def test_ignores_missing_hidden_and_unregistered(self):
        for key in ("basic", "pinea_desk", "launcher", "unlisted"):
            self.install(key)
        (self.install("no_file", None) / "main.py").mkdir()
        self.assertEqual(self.read("[basic]\n[pinea_desk]\n[launcher]\n[missing]\n[no_file]\n"), [])

    def test_unsafe_id_or_entry_does_not_get_listed(self):
        for key in ("trick", "bad id", "bad;id", "-flag", "alt", "safe_2"):
            self.install(key)
        (self.root.parent / "main.py").touch()
        apps = self.read(
            "[..]\n[bad id]\n[bad;id]\n[-flag]\n[trick]\nexec=../safe_2/main.py\n"
            "[alt]\nexec=main.sh\n[safe_2]\nname[zh]=\nname=Visible\n"
        )
        self.assertEqual([a["name"] for a in apps], ["Visible"])

    def test_broken_sections_duplicate_and_names(self):
        for key in ("a", "b", "c"):
            self.install(key)
        apps = self.read(
            "; comment\n [a] ; comment\n name = A=100% \n[broken\nname=wrong\n"
            "[b]\nname[zh-cn]=中文\n[c]\n# no name\n[a]\nname=duplicate\n"
        )
        self.assertEqual([a["name"] for a in apps], ["A=100%", "中文", "c"])

    def test_lottie_prefers_sibling_png_and_falls_back(self):
        directory = self.install("settings", "settings")
        assets = directory / "assets"
        assets.mkdir()
        (assets / "settings.json").touch()
        fallback = directory / "icon.png"
        preferred = assets / "settings.png"
        body = "[settings]\nicon=assets/settings.json\nexec=settings\n"
        self.assertEqual(self.read(body)[0]["icon"], "")
        fallback.touch()
        self.assertEqual(list_apps(self.root)[0]["icon"], str(fallback))
        preferred.touch()
        self.assertEqual(list_apps(self.root)[0]["icon"], str(preferred))

    def test_untrusted_icons_never_escape(self):
        outside = self.install("sibling") / "other.png"
        outside.touch()
        self.install("viewer")
        for name in ("../sibling/other.png", str(outside), "..\\sibling\\other.png", "bad\x00.png"):
            with self.subTest(name=name):
                self.assertEqual(self.read("[viewer]\nicon=" + name)[0]["icon"], "")

    def test_external_symlinks_are_rejected(self):
        target = self.install("target")
        (target / "other.png").touch()
        viewer = self.install("viewer")
        other = self.install("other", None)
        try:
            (viewer / "assets").symlink_to(target, target_is_directory=True)
            (self.root / "alias").symlink_to(target, target_is_directory=True)
            (other / "main.py").symlink_to(target / "main.py")
        except (OSError, NotImplementedError):
            self.skipTest("Creating symlinks is unavailable on this host")
        self.assertEqual(
            self.read("[alias]\n[other]\n[viewer]\nicon=assets/other.png\n"),
            [{"id": "viewer", "name": "viewer", "icon": "", "managed": False}],
        )

    def test_missing_file_and_new_install_are_read_only(self):
        self.assertEqual(list_apps(self.root), [])
        self.assertFalse(self.info.exists())
        self.assertEqual(self.read("[future_app]\nname=Future\n"), [])
        before = self.info.read_bytes()
        self.install("future_app")
        self.assertEqual(list_apps(self.root)[0]["id"], "future_app")
        self.assertEqual(self.info.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
