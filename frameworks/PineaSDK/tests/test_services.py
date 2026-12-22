"""Offline service contracts for the PC source tree and Linux staging trees.

No systemd, network, devices, customer images or credentials. All persistent
changes are in a disposable directory with fabricated apps, models and jobs.
"""

import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, Mock, patch
import zipfile

BASE = Path(__file__).resolve().parents[2]
STAGED = not (BASE / "PineaSDK/app/pinea_tools.py").is_file()
SDK = BASE / ("candidate/sdk" if STAGED else "PineaSDK/app")


def service(name):
    path = BASE / "candidate" / name if STAGED else BASE.parent / "apps" / name
    if not STAGED:
        path = path / "app"
    spec = spec_from_file_location(name + "_service", path / "service_adapter.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.object(sys, "path", [str(SDK), *sys.path]):
    import pinea_tools as tools

    store, hub, pico, ota = map(service, ["app_store", "maixhub", "picoclaw", "modelbest_update"])


class Sandbox(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()
        # Windows asyncio implements socketpair via its own loopback self-pipe.
        self.scope(patch("socket.create_connection", side_effect=AssertionError("offline")))
        self.scope(patch("socket.getaddrinfo", side_effect=AssertionError("offline")))
        self.proc = self.scope(patch("subprocess.run", side_effect=AssertionError("no process")))
        if not hasattr(os, "fchmod"):
            self.scope(patch.object(os, "fchmod", create=True))
        if os.name == "nt":
            self.scope(
                patch.dict(
                    sys.modules,
                    {"fcntl": types.SimpleNamespace(LOCK_EX=2, LOCK_UN=8, flock=Mock())},
                )
            )

    def scope(self, p):
        obj = p.start()
        self.addCleanup(p.stop)
        return obj

    def zip(self, records):
        p = self.root / "sample.zip"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as archive:
            for key, value in records:
                archive.writestr(key, value)
        return p

    def board_owner(self, unsafe=None):
        original = Path.stat

        def board_stat(p, *a, **k):
            st = original(p, *a, **k)
            if self.root not in p.parents:
                return st
            parts = list(st)
            parts[4] = 0
            parts[0] = (parts[0] & ~0o022) | (0o002 if p == unsafe else 0)
            return os.stat_result(parts)

        return patch.object(Path, "stat", board_stat)

    def finish(self, svc):
        thread, _ = svc.task
        thread.join(3)
        self.assertFalse(thread.is_alive())
        answer = svc.read()
        self.assertTrue(answer and answer[0] == "sheet")
        return answer[1]


def symlink(name):
    f = zipfile.ZipInfo(name)
    f.create_system = 3
    f.external_attr = (stat.S_IFLNK | 0o777) << 16
    return f


META = "id: meadow\nname: Meadow\nversion: 1.2.3\nexec: main.py\n"
ENTRY = b"# passive test fixture"
VALID = [("app.yaml", META), ("main.py", ENTRY), ("art/mark.txt", b"leaf")]


class AppStore(Sandbox):
    def setUp(self):
        super().setUp()
        self.apps = self.root / "apps"
        self.apps.mkdir()
        self.reg = self.apps / "app.info"
        self.prior = b"[demo]\nname=old\n"
        self.reg.write_bytes(self.prior)
        self.scope(patch.object(store, "APPS", self.apps))
        self.scope(patch.object(store, "INBOX", self.root / "incoming"))
        self.scope(
            patch.dict(
                sys.modules,
                {
                    "registry": types.SimpleNamespace(
                        list_apps=lambda: [{"id": "demo", "name": "Demo"}]
                    ),
                    "session": types.SimpleNamespace(sdk_ready=lambda x: x == "demo"),
                },
            )
        )

    def test_nested_install_and_duplicate_rejection(self):
        p = self.zip([("Meadow/" + k, v) for k, v in VALID] + [("extra.txt", b"ignore")])
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        self.assertEqual(store.digest(p), sha)
        self.assertEqual(store.install(p, sha, self.apps), "meadow")
        target = self.apps / "meadow"
        self.assertEqual((target / "main.py").read_bytes(), ENTRY)
        self.assertEqual((target / "art/mark.txt").read_bytes(), b"leaf")
        self.assertFalse((target / "extra.txt").exists())
        info = self.reg.read_bytes()
        self.assertTrue(info.startswith(self.prior))
        self.assertIn(b"[meadow]", info)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE((target / "main.py").stat().st_mode), 0o755)
        with self.assertRaises(ValueError):
            store.install(p, sha, self.apps)
        self.assertEqual(self.reg.read_bytes(), info)
        self.proc.assert_not_called()

    def test_preview_and_cancel(self):
        svc = store.ServiceAdapter()
        self.addCleanup(svc.close)
        self.assertIn("root", svc.request("init", "")[1])
        self.assertIn("Rust", svc.catalog()[1])
        self.assertIn("demo", svc.request("select", "0")[1])
        p = self.zip(VALID)
        with patch.object(store, "install") as install:
            self.assertIn("wait", svc.inspect(p)[1])
            self.assertIn("confirm", self.finish(svc))
            svc.request("back", "")
            self.assertIsNone(svc.request("commit", ""))
            install.assert_not_called()
            self.assertIn("confirm", svc.inspect(p, True)[1])
            svc.request("commit", "")
            self.finish(svc)
            install.assert_called_once_with(p, store.digest(p))
        self.assertEqual(self.reg.read_bytes(), self.prior)

    def test_changed_archive_and_existing_registration(self):
        p = self.zip(VALID)
        old = store.digest(p)
        self.zip(VALID + [("readme.txt", "new content")])
        with self.assertRaises(ValueError):
            store.install(p, old, self.apps)
        self.reg.write_bytes(b"[meadow]\n")
        with self.assertRaises(ValueError):
            store.install(p, store.digest(p), self.apps)
        self.assertFalse((self.apps / "meadow").exists())

    def test_rollback_on_registry_failure(self):
        p = self.zip(VALID)
        with patch.object(store, "save", side_effect=OSError("synthetic full disk")):
            with self.assertRaises(OSError):
                store.install(p, store.digest(p), self.apps)
        self.assertEqual(self.reg.read_bytes(), self.prior)
        self.assertFalse((self.apps / "meadow").exists())

    def test_untrusted_paths(self):
        p = self.zip(VALID)
        digest = store.digest(p)
        is_link = Path.is_symlink
        for f in [p, self.apps / ".pinea-install.lock", self.reg]:
            # Avoid requiring Windows developer mode to create a real symlink.
            with (
                self.subTest(name=f.name),
                patch.object(Path, "is_symlink", lambda path: path == f or is_link(path)),
                self.assertRaises(ValueError),
            ):
                store.install(p, digest, self.apps)
        self.assertEqual(self.reg.read_bytes(), self.prior)
        self.assertFalse((self.apps / "meadow").exists())

    def test_archive_validation(self):
        cases = [
            [],
            VALID[:1],
            VALID + [("nested/app.yaml", META)],
            VALID + [("../outside", ENTRY)],
            VALID + [("/outside", ENTRY)],
            VALID + [("C:/outside", ENTRY)],
            VALID + [("data/./art", b"")],
            VALID + [(symlink("link.txt"), "art/mark.txt")],
            [("app.yaml", META.replace("meadow", "launcher")), VALID[1]],
            [("app.yaml", META + "id: flower\n"), VALID[1]],
            [("app.yaml", META.replace("main.py", "../main.py")), VALID[1]],
        ]
        for i, records in enumerate(cases):
            with self.subTest(case=i), zipfile.ZipFile(self.zip(records)) as z:
                with self.assertRaises(ValueError):
                    store.check(z)
        with patch.object(store, "LIMIT", 4), zipfile.ZipFile(self.zip(VALID)) as z:
            with self.assertRaises(ValueError):
                store.check(z)
        self.assertFalse((self.root / "outside").exists())


URL = "https://maixhub.com/example"
TOKEN = "mock-only"


class MaixHub(Sandbox):
    def setUp(self):
        super().setUp()
        self.scope(patch.object(hub, "DATA", self.root / "data"))
        self.requests = MagicMock()
        self.scope(patch.dict(sys.modules, {"requests": self.requests}))

    def test_download_policy_and_bounds(self):
        self.assertEqual(
            tools.hub_url("https://cdn.maixhub.com:443/a"), "https://cdn.maixhub.com:443/a"
        )
        for url in [
            "http://maixhub.com",
            "https://maixhub.com.example",
            "https://elsewhere.invalid",
            "https://user@maixhub.com",
            "https://maixhub.com:123",
            "file:///package.zip",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                tools.hub_url(url)
        reply = self.requests.get.return_value.__enter__.return_value
        reply.status_code = 200
        reply.headers = {}
        reply.iter_content.return_value = [b"abc", b"de"]
        with self.assertRaises(ValueError):
            tools.download(URL, self.root / "over", 4)
        tools.download(URL, self.root / "ok", 5)
        self.assertEqual((self.root / "ok").read_bytes(), b"abcde")
        self.assertFalse(self.requests.get.call_args.kwargs["allow_redirects"])
        reply.status_code = 302
        with self.assertRaises(ValueError):
            tools.download(URL, self.root / "redir", 5)
        self.assertFalse((self.root / "redir").exists())

    def test_pairing_boundaries(self):
        data = {"t": "d", "u": URL, "p": "maixcam2", "k": TOKEN}
        self.assertEqual(hub.connection(json.dumps(data), "d"), (URL, TOKEN))
        for k, value in [
            ("t", "u"),
            ("p", "wrong"),
            ("k", ""),
            ("k", "x\ny"),
            ("u", "http://maixhub.com"),
        ]:
            with self.subTest(field=k), self.assertRaises(ValueError):
                hub.connection(json.dumps({**data, k: value}), "d")
        svc = hub.ServiceAdapter()
        self.addCleanup(svc.close)
        svc.kind = "d"
        sheet = svc.scanned(json.dumps(data))[1]
        self.assertIn("confirm", sheet)
        self.assertNotIn(TOKEN, sheet)
        svc.request("back", "")
        self.assertIsNone(svc.access)
        self.requests.post.assert_not_called()

    def test_import_models_without_code(self):
        root = self.root / "models"
        files = [("kit/m.axmodel", b"synthetic"), ("kit/m.mud", "metadata")]
        folder = hub.import_data(self.zip(files), root)
        self.assertEqual(folder.parent, root)
        self.assertEqual((folder / "kit/m.axmodel").read_bytes(), b"synthetic")
        for i, case in enumerate(
            [
                [],
                files[1:],
                files + [("main.py", ENTRY)],
                files + [("../outside.txt", "bad")],
                files + [(symlink("alias.txt"), "kit/m.axmodel")],
            ]
        ):
            with self.subTest(case=i), self.assertRaises(ValueError):
                hub.import_data(self.zip(case), root)
            self.assertEqual(list(root.iterdir()), [folder])

    def test_download_requires_second_confirmation(self):
        svc = hub.ServiceAdapter()
        self.addCleanup(svc.close)
        svc.kind = "d"
        svc.access = (URL, TOKEN)
        response = self.requests.post.return_value.__enter__.return_value
        response.status_code = 200
        response.raw.read.return_value = json.dumps(
            {"code": 0, "data": {"model": URL, "name": "Test"}}
        ).encode()

        def fake_download(url, path, maximum):
            self.assertEqual(url, URL)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("demo.axmodel", "synthetic")

        with patch.object(hub, "download", side_effect=fake_download) as get:
            self.assertIn("confirm", svc.handshake()[1])
            get.assert_not_called()
            svc.request("commit", "")
            self.assertIn("已导入", self.finish(svc))
            get.assert_called_once()
        self.assertFalse(self.requests.post.call_args.kwargs["allow_redirects"])
        self.assertEqual(len(list(hub.DATA.glob("models/model-*/demo.axmodel"))), 1)

    def test_capture_cancel_and_save(self):
        svc = hub.ServiceAdapter()
        self.addCleanup(svc.close)
        image = Mock()
        image.to_jpeg.return_value.to_bytes.return_value = b"test image"
        svc.frame, svc.camera = image, Mock()
        self.assertIn("confirm", svc.shoot()[1])
        self.assertIsNone(svc.camera)
        svc.request("back", "")
        self.assertIsNone(svc.pic)
        self.assertFalse(hub.DATA.exists())
        svc.frame = image
        svc.shoot()
        svc.request("commit", "")
        self.assertIn("已保存", self.finish(svc))
        paths = list(hub.DATA.glob("dataset/*.jpg"))
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].read_bytes(), b"test image")
        self.requests.post.assert_not_called()

    def test_upload_only_after_confirmation(self):
        svc = hub.ServiceAdapter()
        self.addCleanup(svc.close)
        svc.access = (URL, TOKEN)
        svc.frame = Mock()
        svc.frame.to_jpeg.return_value.to_bytes.return_value = b"fixture"
        self.requests.post.return_value.status_code = 200
        self.requests.post.return_value.json.return_value = {"code": 0}
        svc.shoot()
        self.requests.post.assert_not_called()
        svc.request("commit", "")
        self.assertIn("上传完成", self.finish(svc))
        self.assertEqual(self.requests.post.call_args.kwargs["data"], b"fixture")
        self.assertFalse(self.requests.post.call_args.kwargs["allow_redirects"])
        self.assertIsNone(svc.pic)

    def test_transport_success_with_declined_upload(self):
        svc = hub.ServiceAdapter()
        self.addCleanup(svc.close)
        svc.access = (URL, TOKEN)
        svc.pic = b"test"
        self.requests.post.return_value.status_code = 200
        self.requests.post.return_value.json.return_value = {"code": 1}
        with self.assertRaises(ValueError):
            svc.store()
        svc.home()
        self.assertIsNone(svc.pic)
        self.assertIsNone(svc.access)


class PicoClaw(Sandbox):
    def setUp(self):
        super().setUp()
        self.scope(patch.object(pico, "BASE", self.root))
        self.svc = pico.ServiceAdapter()
        self.addCleanup(self.svc.close)

    def test_configuration(self):
        # Synthetic JSON is valid YAML. A stand-in parser avoids requiring PyYAML on PC.
        path = self.root / ".security.yml"
        with (
            self.board_owner(),
            patch.dict(sys.modules, {"yaml": types.SimpleNamespace(safe_load=json.loads)}),
        ):
            for key in ("channels", "channel_list"):
                path.write_text(json.dumps({key: {"pico": {"token": TOKEN}}}), encoding="utf8")
                self.assertEqual(pico.local_secret(), TOKEN)
            with self.board_owner(path), self.assertRaises(ValueError):
                pico.local_secret()
            path.write_text(
                json.dumps({"channels": {"pico": {"token": "bad\nvalue"}}}), encoding="utf8"
            )
            with self.assertRaises(ValueError):
                pico.local_secret()
            path.write_bytes(b" " * 65537)
            with self.assertRaises(ValueError):
                pico.local_secret()

    def test_events(self):
        old = ("a", "first")

        def event(kind, mid="a", **kwargs):
            return {"type": kind, "payload": {"message_id": mid, "content": "new", **kwargs}}

        for e in [
            event("message.update", "b"),
            event("message.create", thought=True),
            event("message.create", tool_calls=[{}]),
            event("message.delete", "b"),
        ]:
            self.assertEqual(pico.update(e, old), old)
        self.assertEqual(pico.update(event("message.update"), old), ("a", "new"))
        self.assertIsNone(pico.update(event("message.delete"), old))
        with self.assertRaises(ValueError):
            pico.update({"type": "error"}, old)

    def test_gateway_reply(self):
        sid = self.svc.sid
        queue = iter(
            [
                {"type": "message.create", "payload": {"message_id": "a", "content": "partial"}},
                {"type": "message.update", "payload": {"message_id": "a", "content": "answer"}},
                {
                    "type": "message.create",
                    "session_id": "elsewhere",
                    "payload": {"message_id": "b", "content": "other session"},
                },
                {"type": "typing.stop"},
            ]
        )
        packets = []

        class Link:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def send(self, payload):
                packets.append(json.loads(payload))

            async def recv(self):
                return json.dumps(next(queue))

        def connect(url, *, additional_headers, proxy=True, **kwargs):
            self.assertEqual(url, "ws://127.0.0.1:18790/pico/ws?session_id=" + sid)
            self.assertEqual(additional_headers["Authorization"], "Bearer " + TOKEN)
            self.assertIsNone(proxy)
            return Link()

        with (
            patch.dict(sys.modules, {"websockets": types.SimpleNamespace(connect=connect)}),
            patch.object(pico, "local_secret", return_value=TOKEN),
        ):
            self.assertIn("confirm", self.svc.propose("hi")[1])
            self.assertFalse(packets)
            self.svc.request("commit", "")
            self.assertIn("answer", self.finish(self.svc))
        self.assertEqual(len(packets), 1)
        self.assertEqual(packets[0]["type"], "message.send")
        self.assertEqual(packets[0]["session_id"], sid)
        self.assertEqual(packets[0]["payload"], {"content": "hi"})
        self.assertEqual(self.svc.history, [("hi", "answer")])
        self.svc.reset()
        self.assertFalse(self.svc.history)
        self.assertNotEqual(self.svc.sid, sid)
        self.proc.assert_not_called()

    def test_error_and_history_limit(self):
        with patch.object(pico, "ask", side_effect=OSError) as ask:
            self.assertNotIn("confirm", self.svc.propose("x" * 47)[1])
            ask.assert_not_called()
            self.assertIn("未返回", self.svc.run("hello")[1])
            self.assertFalse(self.svc.history)
        with patch.object(pico, "ask", return_value="local reply"):
            for n in range(16):
                self.svc.run(str(n))
        self.assertEqual(len(self.svc.history), 12)
        self.assertEqual(self.svc.history[0][0], "15")
        self.svc.close()
        self.assertFalse(self.svc.history)

    def test_voice_choice_has_no_send(self):
        mic = Mock()
        mic.init.return_value = 0

        def digit(interval, notify):
            notify("2", 1)
            return 0

        mic.digit.side_effect = digit
        fake = types.SimpleNamespace(
            nn=types.SimpleNamespace(
                Speech=Mock(return_value=mic), SpeechDevice=types.SimpleNamespace(DEVICE_MIC=1)
            )
        )
        with patch.dict(sys.modules, {"maix": fake}), patch.object(pico, "ask") as ask:
            self.assertIn("confirm", self.svc.voice()[1])
            mic.init.assert_not_called()
            self.svc.request("commit", "")
            response = self.finish(self.svc)
            self.assertIn("confirm", response)
            self.assertIn("边缘计算", response)
            mic.deinit.assert_called_once()
            self.svc.request("back", "")
            ask.assert_not_called()


class OfficialUpdate(Sandbox):
    def setUp(self):
        super().setUp()
        self.scope(patch.object(ota, "ROOT", self.root))
        self.scope(patch.object(ota, "ENGINE", self.root / "updater"))
        self.core = Mock(UPDATER_VERSION="1.0.0", HERE=self.root / "updater/releases/1.0.0")
        self.core.current_version.return_value = "1.1.0"
        self.core.pending.return_value = None
        self.core.check.return_value = {
            "version": "1.2.3",
            "size": 990,
            "release_notes": "local example",
        }
        self.svc = ota.ServiceAdapter()
        self.addCleanup(self.svc.close)

    def test_engine_path_permissions_and_environment(self):
        folder = self.core.HERE
        folder.mkdir(parents=True)
        for name in ("updater.py", "runtime_state.py", "contract.py"):
            (folder / name).write_bytes(b"# fake, never executed")
        self.core.__file__ = str(folder / "updater.py")
        original = Path.resolve
        current = ota.ENGINE / "current"

        def resolve(path, *a, **k):
            return folder if path == current else original(path, *a, **k)

        before = sys.path.copy()
        with (
            patch.dict(os.environ, {"MODELBEST_ROOT": "", "MAIXAPP_APPS": ""}),
            patch.object(Path, "resolve", resolve),
            patch.dict(sys.modules, {"updater": self.core}),
        ):
            with self.board_owner():
                self.assertIs(ota.engine(), self.core)
                with (
                    patch.dict(os.environ, {"MODELBEST_ROOT": "fake"}),
                    self.assertRaises(ValueError),
                ):
                    ota.engine()
            with self.board_owner(folder / "updater.py"), self.assertRaises(ValueError):
                ota.engine()
        self.assertEqual(before, sys.path)
        with (
            patch.object(Path, "resolve", return_value=self.root / "other"),
            self.assertRaises(ValueError),
        ):
            ota.engine()

    def test_inspection_requires_consent_and_never_auto_applies(self):
        with patch.object(ota, "engine", return_value=self.core):
            self.assertIn("root", self.svc.request("init", "")[1])
            self.assertIn("校验通过", self.svc.request("select", "1")[1])
            self.core.check.assert_not_called()
            self.svc.request("back", "")
            self.assertIn("confirm", self.svc.request("select", "0")[1])
            self.core.check.assert_not_called()
            self.svc.request("commit", "")
            self.assertIn("1.2.3", self.finish(self.svc))
            self.core.check.assert_called_once_with("modelbest_update")
            self.assertIn("confirm", self.svc.request("select", "1")[1])
            self.svc.request("back", "")
            self.assertIsNone(self.svc.request("commit", ""))
            self.core.confirm.assert_not_called()
            self.proc.assert_not_called()

    def test_handoff_is_bound_to_confirmed_job(self):
        self.proc.side_effect = None
        self.proc.return_value.returncode = 0
        with (
            patch.object(ota, "engine", return_value=self.core),
            patch.object(Path, "is_file", return_value=True),
        ):
            self.svc.home()
            self.svc.check()
            self.svc.resume(None)
            self.proc.assert_not_called()
            self.assertIn("已交给", self.svc.request("commit", "")[1])
            self.core.confirm.assert_called_once_with(self.core.check.return_value)
            self.proc.assert_called_once()
            cmd = self.proc.call_args.args[0]
            self.assertEqual(cmd[0], "/usr/bin/systemd-run")
            self.assertEqual(cmd[-2:], [str(self.core.HERE / "updater.py"), "resume"])
            self.assertFalse(self.proc.call_args.kwargs.get("shell"))
            self.assertIsNone(self.svc.request("commit", ""))
            self.proc.assert_called_once()

    def test_pending_change_or_unavailable_service(self):
        newer = {"to": "1.2.4"}
        self.core.pending.return_value = newer
        with patch.object(ota, "engine", return_value=self.core):
            self.assertIn("继续更新", self.svc.home()[1])
            with patch.object(Path, "is_file", return_value=True):
                self.svc.submit({"to": "1.2.3"})
                self.svc.submit(None)
            with patch.object(Path, "is_file", return_value=False):
                self.assertIn("未提交", self.svc.submit(newer)[1])
        self.core.confirm.assert_not_called()
        self.proc.assert_not_called()

    def test_resume_does_not_confirm_twice(self):
        job = {"to": "1.2.3"}
        self.core.pending.return_value = job
        self.proc.side_effect = None
        self.proc.return_value.returncode = 1
        with (
            patch.object(ota, "engine", return_value=self.core),
            patch.object(Path, "is_file", return_value=True),
        ):
            self.svc.home()
            self.assertIn("confirm", self.svc.request("select", "0")[1])
            self.proc.assert_not_called()
            self.assertIn("未能启动", self.svc.request("commit", "")[1])
            self.proc.assert_called_once()
            self.core.confirm.assert_not_called()
            self.core.check.assert_not_called()

    def test_no_update_or_engine(self):
        with patch.object(ota, "engine", side_effect=OSError):
            self.assertIn("不可用", self.svc.home()[1])
        self.core.check.return_value = None
        with patch.object(ota, "engine", return_value=self.core):
            self.svc.home()
            self.assertIn("最新版本", self.svc.check()[1])
        self.core.confirm.assert_not_called()
        self.proc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
