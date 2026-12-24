"""Exercise the release installer on a synthetic root. Never contact systemd or a device."""

import io
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "pinea_installer", ROOT / "tools/packaging/installer.py"
)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

ORIGINAL = b"[benchmark]\n[settings]\n[modelbest_update]\n[camera]\n"


def package(extra=None, corrupt=False, unknown=False):
    names = [
        installer.FRONTEND,
        installer.SESSION,
        "maixapp/apps/minicpm_go/main.py",
        "maixapp/apps/pinea_desk/main.py",
        installer.RELEASE + "/sdk/pinea_runtime.py",
        *("etc/systemd/system/" + s for s in installer.UNITS),
    ]
    apps = ["app_" + str(n) for n in range(50)]
    names.extend(installer.RELEASE + "/" + a + "/libapp.so" for a in apps)
    if extra:
        names.append(extra)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:

        def write(name, body):
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, body)

        files = {}
        write("__main__.py", b"# test")
        for name in names:
            body = name.encode()
            files[name] = dict(size=len(body), mode=0o644, sha256=installer.sha(body))
            write("payload/" + name, body + b"x" if corrupt else body)
        write("manifest.json", json.dumps(dict(files=files, apps=apps)).encode())
        if unknown:
            write("secrets", b"unexpected")
    return zipfile.ZipFile(data)


class PackageTests(unittest.TestCase):
    def test_rejects_unsafe_paths_tarballs_and_secrets(self):
        for name in (
            "../path",
            "/etc/passwd",
            "opt/pineacam/rust-public/../sdk/evil.py",
            "maixapp/apps/minicpm_go/voice.wav",
            "maixapp/apps/minicpm_go/map.key",
            installer.RELEASE + "/gesture_classifier/libapp.so",
            "usr/local/libexec/pineadesk/user.rgbz",
            "etc/systemd/system/unknown.service",
            "maixapp/apps/minicpm_go/node_bundle.zip",
        ):
            with self.subTest(name=name), package(extra=name) as z, self.assertRaises(RuntimeError):
                installer.verify(z)

    def test_rejects_hash_and_inventory_tampering(self):
        for args in (dict(corrupt=True), dict(unknown=True)):
            with self.subTest(args=args), package(**args) as z, self.assertRaises(RuntimeError):
                installer.verify(z)

    def test_preserves_existing_destination(self):
        with tempfile.TemporaryDirectory() as td, package() as z:
            root = Path(td)
            path = root / installer.SESSION
            path.parent.mkdir(parents=True)
            path.write_bytes(b"existing")
            with self.assertRaises(RuntimeError):
                installer.Install(root, z).stage(lambda: None)
            self.assertEqual(path.read_bytes(), b"existing")
            self.assertFalse((root / installer.STATE).exists())

    def test_failed_trial_restores_factory_launcher(self):
        with tempfile.TemporaryDirectory() as td, package() as z:
            inst = installer.Install(Path(td), z)
            with (
                patch.object(inst, "installed"),
                patch.object(inst, "ready", return_value=False),
                patch.object(installer.time, "sleep"),
                patch.object(installer, "ctl") as ctl,
            ):
                with self.assertRaisesRegex(RuntimeError, "desktop not ready"):
                    inst.trial()
                self.assertEqual(
                    ctl.call_args_list.count(unittest.mock.call("restart", installer.LAUNCHER)), 2
                )
                self.assertFalse(inst.runtime.exists())
                self.assertFalse(inst.boot.exists())

    def test_activation_needs_a_running_trial_and_respects_dropins(self):
        with tempfile.TemporaryDirectory() as td, package() as z:
            inst = installer.Install(Path(td), z)
            with (
                patch.object(inst, "installed"),
                patch.object(inst, "ready", return_value=False),
                patch.object(installer, "ctl") as ctl,
            ):
                with self.assertRaises(RuntimeError):
                    inst.enable()
                installer.write(inst.runtime, installer.DROPIN)
                with self.assertRaises(RuntimeError):
                    inst.enable()
                installer.write(inst.boot, b"local")
                with self.assertRaises(RuntimeError):
                    inst.revert_launcher()
                self.assertEqual(inst.boot.read_bytes(), b"local")
                self.assertTrue(inst.runtime.is_file())
                ctl.assert_not_called()


@unittest.skipUnless(os.name == "posix", "requires Linux symlinks and modes")
class FilesystemTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.info = self.root / installer.INFO
        self.info.parent.mkdir(parents=True)
        self.info.write_bytes(ORIGINAL)
        z = package()
        self.addCleanup(z.close)
        self.inst = installer.Install(self.root, z)

    def test_preserves_private_data_and_new_registrations(self):
        self.inst.stage(lambda: None)
        self.inst.installed(full=True)
        later = b"[later]\nexec=main.py\n"
        self.info.write_bytes(self.info.read_bytes() + later)
        private = self.root / installer.DATA / "personal"
        private.parent.mkdir(parents=True)
        private.write_bytes(b"personal data")
        self.inst.cleanup()
        self.assertEqual(self.info.read_bytes(), ORIGINAL + later)
        self.assertEqual(private.read_bytes(), b"personal data")
        self.assertFalse(os.path.lexists(self.inst.link))
        self.assertTrue(all(not (self.root / name).exists() for name in self.inst.files))

    def test_preparation_failure_and_reinstall(self):
        def fail():
            raise RuntimeError("injected")

        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.inst.stage(fail)
        self.assertEqual(self.info.read_bytes(), ORIGINAL)
        self.inst.stage(lambda: None)
        self.inst.installed(full=True)
        self.inst.cleanup()

    def test_foreign_parent_and_modified_executable(self):
        (self.root / "opt").symlink_to(self.root / "maixapp")
        with self.assertRaises(RuntimeError):
            self.inst.stage(lambda: None)
        (self.root / "opt").unlink()
        self.inst.stage(lambda: None)
        target = self.root / installer.FRONTEND
        target.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.inst.trial()
        self.inst.cleanup()
        self.assertEqual(target.read_bytes(), b"changed")
