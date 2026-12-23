"""Offline checks for the 1.1.12 client protocol and app version policy."""

import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import session, client


class VerifiedRoutes(unittest.TestCase):
    def test_version_matrix(self):
        rows = {
            row["id"]: row
            for row in json.loads(
                (ROOT / "tests" / "fixtures" / "firmware_1_1_12.json").read_text(encoding="utf8")
            )
        }
        policies = {**session.ALLOWED, **session.EXPERIMENTAL, **session.EXTENDED}
        self.assertEqual(len(policies), 35)
        for name, digest in policies.items():
            with self.subTest(name=name):
                self.assertEqual(rows[name]["entry"], "python")
                if name != "minicpm_go":
                    self.assertEqual(rows[name]["sha256"], digest)
        self.assertTrue(session.NEEDS_NOTICE.keys() <= session.RESOURCE_CLIENTS)
        self.assertTrue(session.MAP_ENTRIES.keys() <= session.NEEDS_NOTICE.keys())
        with patch.object(session, "verified", return_value=True):
            self.assertTrue(all(session.managed_python(k) for k in policies))
            self.assertEqual(len(session.SDK_PAGES), 51)
            for key in session.SDK_PAGES:
                self.assertEqual(
                    session.managed_python(key), key not in ("photos", "settings"), key
                )
            self.assertFalse(session.managed_python("@stock"))
        with patch.object(session, "verified", return_value=False):
            self.assertFalse(
                any(session.managed_python(k) for k in set(policies) | session.SDK_PAGES)
            )
        with patch.object(session, "sdk_ready", return_value=False):
            for name in session.SDK_SERVICES.keys() | session.SDK_CAMERAS:
                self.assertFalse(session.managed_python(name), name)

    def test_only_pinned_go_builds_and_one_launcher(self):
        self.assertEqual(
            len(
                {
                    session.GO53_ELF,
                    session.GO53_PORTABLE_ELF,
                    session.GO53_MODULAR_ELF,
                    session.GO_FRONTEND_ELF,
                    session.GO_PROGRESS_ELF,
                }
            ),
            5,
        )
        for pin in (
            session.GO53_ELF,
            session.GO53_PORTABLE_ELF,
            session.GO53_MODULAR_ELF,
            session.GO_FRONTEND_ELF,
            session.GO_PROGRESS_ELF,
            session.GO53_ENTRY,
        ):
            self.assertRegex(pin, "^[0-9a-f]{64}$")
        old, portable, modular = b"legacy" * 2000, b"portable" * 2000, b"modular" * 2000
        normalized = b"normalized" * 2000
        progress = b"progress" * 2000
        root = session.APPS / "minicpm_go"

        def check(blob, *, mode=0o100755, links=1, entry=b"main"):
            def attrs(path, *, follow_symlinks=True):
                flags = {"main.py": 0o100644, "go-ui53": mode}.get(path.name, 0o40755)
                return SimpleNamespace(
                    st_uid=0, st_gid=0, st_mode=flags, st_nlink=links, st_size=len(blob)
                )

            with (
                patch.multiple(
                    session,
                    GO53_ENTRY=hashlib.sha256(b"main").hexdigest(),
                    GO53_ELF=hashlib.sha256(old).hexdigest(),
                    GO53_PORTABLE_ELF=hashlib.sha256(portable).hexdigest(),
                    GO_FRONTEND_ELF=hashlib.sha256(normalized).hexdigest(),
                    GO_PROGRESS_ELF=hashlib.sha256(progress).hexdigest(),
                    GO53_MODULAR_ELF=hashlib.sha256(modular).hexdigest(),
                ),
                patch.object(Path, "resolve", lambda path: path),
                patch.object(Path, "stat", attrs),
                patch.object(Path, "read_bytes", return_value=entry),
                patch.object(Path, "open", return_value=BytesIO(blob)),
            ):
                return session.go_native53(root)

        for data in (old, portable, modular, normalized, progress):
            self.assertTrue(check(data))
            self.assertFalse(check(data[:-1] + b"x"))
            self.assertFalse(check(data, mode=0o100775))
            self.assertFalse(check(data, links=2))
            self.assertFalse(check(data, entry=b"changed"))

    def test_thermal_exception_is_exact_and_file_only(self):
        digest = hashlib.sha256(b"demo").hexdigest()

        def check(name, *, uid=0, gid=0, mode=0o100775, parent=0o40750, source=b"demo"):
            def attrs(path, *, follow_symlinks=True):
                if path.name == "main.py":
                    return SimpleNamespace(
                        st_uid=uid, st_gid=gid, st_mode=mode, st_size=len(source)
                    )
                return SimpleNamespace(st_uid=0, st_gid=0, st_mode=parent)

            with (
                patch.dict(session.EXTENDED, {name: digest}),
                patch.object(Path, "stat", attrs),
                patch.object(Path, "resolve", lambda x: x),
                patch.object(Path, "read_bytes", return_value=source),
            ):
                return session.verified(name)

        self.assertTrue(check("thermal160_camera"))
        for kwargs in [
            dict(uid=5),
            dict(gid=5),
            dict(mode=0o100777),
            dict(mode=0o104775),
            dict(parent=0o40775),
            dict(source=b"modified"),
        ]:
            self.assertFalse(check("thermal160_camera", **kwargs))
        self.assertFalse(check("scan_qrcode"))

    def test_indirect_ota_path_and_digest_both_checked(self):
        root = session.MAP_ROOT
        release = root / "releases" / "1.1.12"
        name = "map_vision_cam2"
        with (
            patch.object(Path, "is_symlink", return_value=True),
            patch.object(Path, "lstat", return_value=SimpleNamespace(st_uid=0)),
            patch.object(Path, "resolve", return_value=release) as resolve,
            patch.object(session, "_pinned", return_value=True) as pin,
        ):
            self.assertTrue(session._map_verified(name))
            self.assertEqual(pin.call_count, 3)
            self.assertEqual(
                pin.call_args.args[1], release / "apps" / name / "device" / "cam2_app.py"
            )
            pin.side_effect = [True, True, False]
            self.assertFalse(session._map_verified(name))
            resolve.return_value = root / "releases" / "next"
            self.assertFalse(session._map_verified(name))

    def test_reject_changed_module_and_release_after_boot(self):
        name = "map_vision_cam2"
        mod = SimpleNamespace(__file__="/unexpected/cam2_app.py")
        with (
            patch.object(client, "verified", return_value=True) as verified,
            patch.object(Path, "resolve", lambda p: p),
            patch.dict(sys.modules, {"device.cam2_app": mod}),
        ):
            with self.assertRaises(client.ReturnToDesk):
                client._check_live_ui(name)
            mod.__file__ = str(
                session.MAP_ROOT / "releases" / "1.1.12" / "apps" / name / "device" / "cam2_app.py"
            )
            client._check_live_ui(name)
            verified.return_value = False
            with self.assertRaises(client.ReturnToDesk):
                client._check_live_ui(name)


class Protocol(unittest.TestCase):
    def test_idle_heartbeat_only_for_authorized_active_clients(self):
        sess = session.Session("usb_hand_ctrl")
        sess.sock = Mock()
        sess.sock.recv.return_value = b"L"
        with patch.object(session.select, "select", return_value=([sess.sock], [], [])):
            with self.assertRaises(ValueError):
                sess.step(Mock(), Mock())
            sess.ready = True
            sess.step(Mock(), Mock())
            sess.sock.sendall.assert_called_once_with(b"K")
            sess.request_stop()
            sess.step(Mock(), Mock())
            sess.sock.sendall.assert_called_with(b"Y")
            sess.app_id = "minicpm_go"
            with self.assertRaises(ValueError):
                sess.step(Mock(), Mock())

    def simulate(self, name, execute):
        original = Mock(return_value=False)
        maix = SimpleNamespace(
            app=SimpleNamespace(need_exit=original, set_exit_flag=Mock()),
            display=SimpleNamespace(),
            touchscreen=SimpleNamespace(),
            image=Mock(),
            err=Mock(),
            comm=Mock(),
            key=Mock(),
            sys=Mock(),
        )
        maix.sys.device_configs.return_value = {"disp_flip": "1", "disp_mirror": "0"}
        trace = []
        link = Mock()
        link.sendall.side_effect = trace.append
        link.recv.side_effect = lambda n: {b"T": session.POS.pack(87, 102, 1), b"L": b"Y"}.get(
            trace[-1], b"K"
        )
        frame = bytearray(session.CAPACITY)
        clock = Mock(return_value=2.0)

        def isolated(*args, **kwargs):
            execute(maix, frame, clock)

        # This harness models the Python fallback, even on a board with the Rust
        # replacement installed. Never dispatch a real app under its frozen clock.
        with (
            patch.object(session, "sdk_ready", return_value=False),
            patch.dict(sys.modules, {"maix": maix}),
            patch.object(client, "verified", return_value=True),
            patch.object(client.Path, "cwd", return_value=client.APPS / name),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(sys, "argv", []),
            patch.object(client.time, "monotonic", clock),
            patch.object(client.runpy, "run_path", side_effect=isolated),
        ):
            client.serve(name, link, frame)
        self.assertIs(maix.app.need_exit, original)
        return trace

    def test_still_hid_error_page_can_exit_without_any_touch_or_new_frame(self):
        def demo(maix, frame, clock):
            self.assertFalse(maix.app.need_exit())
            clock.return_value = 2.21
            self.assertTrue(maix.app.need_exit())
            maix.app.set_exit_flag.assert_called_once_with(True)

        self.assertEqual(self.simulate("usb_hand_ctrl", demo), [b"I", b"L"])

    def test_thermal_orientation_relative_to_panel_in_both_directions(self):
        def demo(maix, frame, clock):
            display = maix.display.Display()
            ts = maix.touchscreen.TouchScreen()
            display.set_hmirror(False)
            display.set_vflip(True)
            self.assertEqual(ts.read(), [87, 102, 1])
            display.set_vflip(False)
            display.set_hmirror(True)
            self.assertEqual(ts.read(), [552, 377, 1])

        self.assertEqual(self.simulate("thermal160_camera", demo), [b"I", b"T", b"T"])
        for channels in (3, 4):
            raw = b"A" * channels + b"B" * ((640 * 480 - 1) * channels)
            self.assertIs(client._mirror(raw, channels, False, False), raw)
            result = client._mirror(raw, channels, True, True)
            self.assertEqual(result, b"B" * ((640 * 480 - 1) * channels) + b"A" * channels)

    def test_resource_cleanup_is_joined_before_next_owner(self):
        for name in ("face_recognizer", "usb_hand_ctrl", "map_ocr_cam2"):
            sess = session.Session(name)
            sess.proc = proc = Mock()
            proc.poll.return_value = None
            sess.finished = True
            with patch.object(session, "reap") as reap, patch("threading.Thread") as thread:
                sess.close()
                reap.assert_called_once_with(proc)
                thread.assert_not_called()
