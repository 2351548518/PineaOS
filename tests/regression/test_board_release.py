"""Exercise the release installer on a synthetic root. Never contact systemd or a device."""

import io
from contextlib import contextmanager
import importlib.util
import json
import os
import runpy
import socket
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "pinea_installer", ROOT / "tools/packaging/installer.py"
)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

ORIGINAL = b"[benchmark]\n[settings]\n[modelbest_update]\n[camera]\n"


@contextmanager
def package(extra=None, corrupt=False, unknown=False, omit=None, policy=None, use_real_pins=False):
    names = [
        installer.CONVERTER,
        installer.RELEASE + "/gesture_classifier/gesture_adapter.py",
        installer.FRONTEND,
        installer.SESSION,
        "maixapp/apps/minicpm_go/main.py",
        "maixapp/apps/pinea_desk/main.py",
        installer.RELEASE + "/sdk/pinea_runtime.py",
        *("etc/systemd/system/" + s for s in installer.UNITS),
        *installer.ext.FILES,
    ]
    apps = ["gesture_classifier"] + ["app_" + str(n) for n in range(50)]
    names.extend(installer.RELEASE + "/" + a + "/libapp.so" for a in apps)
    if extra:
        names.append(extra)
    if omit:
        names.remove(omit)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:

        def write(name, body):
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, body)

        files = {}
        write("__main__.py", b"# test")
        for filename in installer.ext.MODULES:
            write(filename, b"# synthetic module")
        for name in names:
            body = name.encode()
            if name == installer.ext.POLICY:
                body = policy or b'{"enabled":false,"servers":{}}'
            files[name] = dict(size=len(body), mode=0o644, sha256=installer.sha(body))
            write("payload/" + name, body + b"x" if corrupt else body)
        write("manifest.json", json.dumps(dict(files=files, apps=apps)).encode())
        if unknown:
            write("secrets", b"unexpected")
    pins = (
        installer.ext.PINNED
        if use_real_pins
        else {name: installer.sha(name.encode()) for name in installer.ext.PINNED}
    )
    with patch.object(installer.ext, "PINNED", pins), zipfile.ZipFile(data) as z:
        yield z


class PackageTests(unittest.TestCase):
    def test_linux_shell_template_independent_of_build_host(self):
        shell = runpy.run_path(str(ROOT / "agent/MiniCPM_Go/tools/install_shell.py"))
        units = shell["definitions"](907, 906)
        self.assertIn("RootDirectory=/opt/pineacam/agentshell\n", units[shell["worker"]])
        self.assertIn("Where=/opt/pineacam/agentshell/work\n", units[shell["work"]])
        self.assertIn(",uid=907,gid=906\n", units[shell["work"]])
        self.assertIn("User=minicpm-shell\n", units[shell["worker"]])

    def test_rejects_stale_pet_sheet(self):
        from runtime_release import check_art

        src = b"renderer\n"
        art = b"PET2" + zlib.crc32(src).to_bytes(4, "little")
        check_art(art, b"renderer\r\n")
        with self.assertRaises(ValueError):
            check_art(art, b"changed\n")

    def test_rejects_unsafe_paths_tarballs_and_secrets(self):
        for name in (
            "../path",
            "/etc/passwd",
            "opt/pineacam/rust-public/../sdk/evil.py",
            "maixapp/apps/minicpm_go/recording.wav",
            "maixapp/apps/minicpm_go/map.key",
            installer.RELEASE + "/gesture_classifier/gesture.weights",
            installer.RELEASE + "/gesture_classifier/clf_dump.npz",
            "usr/local/libexec/pineadesk/user.rgbz",
            "etc/systemd/system/unknown.service",
            "maixapp/apps/minicpm_go/plugin.zip",
            "etc/systemd/system/root@.service",
            "opt/pineacam/mcp52/secret.custom",
            "root/o5_config.json",
        ):
            with self.subTest(name=name), package(extra=name) as z, self.assertRaises(RuntimeError):
                installer.verify(z)

    def test_require_runtime_and_pinned_assets(self):
        for args in (
            {"use_real_pins": True},
            {"omit": installer.ext.APP + "voice.wav"},
            {"omit": installer.ext.APP + "companion54.rgbz"},
            {"omit": installer.ext.UNIT + "minicpm-shell@.service"},
            {"omit": installer.ext.BACKEND + "node"},
            {"policy": b'{"enabled":true,"servers":{}}'},
        ):
            with self.subTest(args=args), package(**args) as z, self.assertRaises(RuntimeError):
                installer.verify(z)

    def test_nested_mcp_archive_must_stay_inside_the_jail(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / installer.ext.BACKEND / "mcp-runtime.zip"
            target.parent.mkdir(parents=True)
            with zipfile.ZipFile(target, "w") as z:
                z.writestr("plugins/../../outside", b"x")
            with self.assertRaisesRegex(RuntimeError, "invalid MCP entry"):
                installer.ext.make_mcp(root, root / "jail")
            self.assertFalse((root / "outside").exists())

    def test_o5_only_removes_our_tool_and_preserves_edits(self):
        ext = installer.ext
        spec = importlib.util.spec_from_file_location(
            "registration", ROOT / "services/o5-board-status/configure.py"
        )
        registration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(registration)
        for action in ("new", "exact", "edited", "already"):
            with (
                self.subTest(action=action),
                tempfile.TemporaryDirectory() as td,
                package() as z,
                patch.object(ext, "trusted", side_effect=lambda x: x),
            ):
                inst = installer.Install(Path(td), z)
                profile, template, source = (
                    inst.root / path for path in (ext.PROFILE, ext.TEMPLATE, ext.TOOL)
                )
                tool = {"name": "get_board_status", "url": "http://127.0.0.1:18765/board-status"}
                old = {
                    "foreground": {"protocolVersion": "5", "omniMode": "video"},
                    "setting": "before",
                }
                if action == "already":
                    registration.register(old, tool)
                raw = json.dumps(old).encode()
                installer.write(source, json.dumps(tool).encode())
                installer.write(template if action == "new" else profile, raw)
                ext.configure(inst, registration.register, installer.write)
                doc = json.loads(profile.read_bytes())
                self.assertEqual(doc["tools"]["custom"]["http"], [tool])
                if action == "edited":
                    doc["setting"] = "retained"
                    doc["tools"]["custom"]["http"].append({"name": "later"})
                    profile.write_text(json.dumps(doc))
                ext.undo_tool(inst, installer.write)
                if action == "edited":
                    doc = json.loads(profile.read_bytes())
                    self.assertEqual(doc["setting"], "retained")
                    self.assertEqual(doc["tools"]["custom"]["http"], [{"name": "later"}])
                elif action == "new":
                    self.assertFalse(profile.exists())
                else:
                    self.assertEqual(profile.read_bytes(), raw)

    def test_rejects_hash_and_inventory_tampering(self):
        for args in (dict(corrupt=True), dict(unknown=True)):
            with self.subTest(args=args), package(**args) as z, self.assertRaises(RuntimeError):
                installer.verify(z)

    @unittest.skipUnless(os.name == "posix", "requires Unix socket reuse semantics")
    def test_live_listener_still_blocks_port_check(self):
        with socket.socket() as live:
            live.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            live.bind(("127.0.0.1", 0))
            live.listen()
            port = live.getsockname()[1]
            with self.assertRaises(OSError):
                installer.check_port(port)
        installer.check_port(port)

    def test_only_pinned_gesture_data_can_be_loaded(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            folder = root / "maixapp/apps/gesture_classifier"
            folder.mkdir(parents=True)
            sample = folder / "test.npz"
            sample.write_bytes(b"original")
            with patch.object(
                installer, "GESTURE_INPUTS", [(sample.name, 8, installer.sha(b"original"))]
            ):
                self.assertEqual(installer.model_inputs(root), [b"original"])
                sample.write_bytes(b"replaced")
                with self.assertRaises(RuntimeError):
                    installer.model_inputs(root)

    def test_preserves_existing_destination(self):
        with tempfile.TemporaryDirectory() as td, package() as z:
            root = Path(td)
            path = root / installer.SESSION
            path.parent.mkdir(parents=True)
            path.write_bytes(b"existing")
            with self.assertRaises(RuntimeError):
                installer.Install(root, z).stage(lambda: bytes(installer.MODEL_SIZE))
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
        z = self.enterContext(package())
        self.inst = installer.Install(self.root, z)

    def test_invalid_model_aborts_and_tampered_model_blocks_launch(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete gesture model"):
            self.inst.stage(lambda: b"short")
        self.assertEqual(self.info.read_bytes(), ORIGINAL)
        self.inst.stage(lambda: bytes(installer.MODEL_SIZE))
        model = self.root / installer.WEIGHTS.lstrip("/")
        model.write_bytes(b"x" * installer.MODEL_SIZE)
        with self.assertRaises(RuntimeError):
            self.inst.installed(full=True)
        self.inst.cleanup()
        self.assertEqual(self.info.read_bytes(), ORIGINAL)

    def test_preserves_private_data_and_new_registrations(self):
        self.inst.stage(lambda: bytes(installer.MODEL_SIZE))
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
        self.inst.stage(lambda: bytes(installer.MODEL_SIZE))
        self.inst.installed(full=True)
        self.inst.cleanup()

    def test_foreign_parent_and_modified_executable(self):
        (self.root / "opt").symlink_to(self.root / "maixapp")
        with self.assertRaises(RuntimeError):
            self.inst.stage(lambda: bytes(installer.MODEL_SIZE))
        (self.root / "opt").unlink()
        self.inst.stage(lambda: bytes(installer.MODEL_SIZE))
        target = self.root / installer.FRONTEND
        target.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.inst.trial()
        self.inst.cleanup()
        self.assertEqual(target.read_bytes(), b"changed")
