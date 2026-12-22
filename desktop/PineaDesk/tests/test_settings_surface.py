"""No app process, sensor, camera or physical display required."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
import os, socket, sys, tempfile, unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main
import native_return
import settings_surface as surface
import desktop_ui as ui


class SurfaceTests(unittest.TestCase):
    NATIVE_APPS = (
        "app_store",
        "camera",
        "classifier",
        "detector",
        "line_tracking",
        "find_blobs",
        "thermal_camera",
        "tof_camera",
    )

    def begin(self, item):
        result = item.start()
        self.addCleanup(item.stop)
        return result

    def setUp(self):
        # Most tests exercise restored vendor programs, even if this machine
        # has the new Rust pages installed. Make both routes explicit.
        self.sdk_ready = self.begin(patch("session.sdk_ready", return_value=False))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.request = self.state / "next"
        self.begin(patch.object(surface, "STATE", self.state))
        self.begin(patch.object(surface, "NEXT", self.request))
        self.eligible = self.begin(patch.object(native_return, "eligible", return_value=True))
        self.compatible = self.begin(patch.object(surface, "compatible", return_value=True))
        self.begin(patch.object(native_return.pacing, "coalesce_listener", return_value=False))
        self.maix = SimpleNamespace(comm=Mock(), key=Mock(), touchscreen=Mock(), display=Mock())
        self.begin(patch.dict(sys.modules, {"maix": self.maix}))
        self.begin(patch.object(main, "read_ahead"))
        self.begin(patch.object(main, "update_status"))
        self.item = {"name": "应用商店", "id": "app_store", "managed": False}
        self.registry = self.begin(patch.object(main, "list_apps", return_value=[self.item]))
        self.h = h = main.Host.__new__(main.Host)
        h.index = {"app_store": self.item}
        h.app, h.ui, h.motion = Mock(), Mock(settings=False), Mock()
        h.paint, h.home, h.handoff, h.hosted, h.warning, h.output = (Mock() for _ in range(6))
        h.standby = Mock(spare=None)
        h.ending = h.error = False
        h.confirm = None
        self.touch = h.touch = Mock()
        self.screen = h.screen = Mock()
        self.pump = self.begin(patch.object(surface, "pump", side_effect=self.first_frame))
        self.begin(patch.object(Path, "iterdir", return_value=[]))
        self.begin(patch.object(surface.os, "listdir", return_value=[]))

    def first_frame(self, mode, display, waiting, stop_after, app, launcher, touch):
        self.assertEqual(mode, "live")
        self.assertEqual(app, "app_store")
        self.assertIsNone(launcher)
        self.assertIs(self.h.screen, self.screen)
        self.assertIs(self.h.touch, self.touch)
        self.assertIs(touch, self.touch)
        self.assertTrue(self.h.ending)
        self.touch.close.assert_not_called()
        self.maix.comm.rm_default_comm_listener.assert_not_called()
        self.maix.key.rm_default_listener.assert_called_once()
        waiting(0.1)
        display(b"pixels", 0)
        return {"frames": 1}

    def choose(self, hold=False):
        self.h.choose("app_store", exclusive=hold)
        self.assertIsNone(self.h.confirm)

    def test_default_keeps_display_and_returns_input(self):
        self.choose()
        self.pump.assert_called_once()
        self.assertFalse(self.h.ending)
        self.assertIs(self.h.screen, self.screen)
        self.assertIs(self.h.touch, self.touch)
        self.assertTrue(self.h.wait_lift)
        self.h.output.assert_called_once_with(b"R", b"pixels")
        self.maix.key.add_default_listener.assert_called_once()
        self.maix.comm.add_default_comm_listener.assert_not_called()
        self.maix.display.Display.assert_not_called()
        self.h.motion.waiting.assert_called_once()
        self.h.home.assert_called_once()
        self.h.hosted.assert_not_called()
        self.h.handoff.assert_not_called()

    def test_hold_uses_compat_without_starting_surface(self):
        self.choose(hold=True)
        self.h.home.assert_not_called()
        self.assertFalse(self.h.handoff.call_args.args[0].get("fast_return"))
        self.assertFalse(self.h.handoff.call_args.args[0].get("native_surface"))
        self.assertTrue(self.h.handoff.call_args.args[0].get("compat"))
        self.assertEqual(self.h.handoff.call_count, 1)
        self.pump.assert_not_called()

    def test_settings_and_photos_are_shell_pages_until_original_explicitly_chosen(self):
        with patch("system_pages.visit") as visit:
            for app in ("settings", "photos"):
                item = dict(self.item, id=app)
                self.h.index[app] = item
                self.h.choose(app)
                visit.assert_called_once_with(self.h, main.update_status, item)
                visit.reset_mock()
                self.h.choose(app, exclusive=True)
                self.assertIsNone(self.h.confirm)
                self.h.handoff.assert_called_once_with(dict(item, managed=False, compat=True))
                self.h.handoff.reset_mock()
                visit.assert_not_called()
        self.pump.assert_not_called()

    def test_missing_or_renamed_registry_stops_before_dispatch(self):
        for current in ([], [dict(self.item, name="changed")]):
            with self.subTest(entries=current):
                self.registry.return_value = current
                self.choose()
                self.h.warning.assert_called_once_with(self.item)
                self.h.warning.reset_mock()
                self.h.handoff.assert_not_called()
                self.pump.assert_not_called()
                self.touch.close.assert_not_called()

    def test_version_change_during_launch_never_replays(self):
        self.compatible.side_effect = [True, False]
        self.choose()
        self.h.warning.assert_called_once_with(self.item)
        self.h.handoff.assert_not_called()
        self.pump.assert_not_called()
        self.touch.close.assert_not_called()

    def test_opt_out_memory_and_incompatible_build_dispatch_directly(self):
        flag = self.state / "disable-settings-surface"
        for reason in ("opt_out", "memory", "version"):
            with self.subTest(reason=reason):
                if reason == "opt_out":
                    flag.touch()
                else:
                    flag.unlink(missing_ok=True)
                self.eligible.return_value = reason != "memory"
                self.compatible.return_value = reason != "version"
                self.choose()
                self.h.handoff.assert_called_once()
                entry = self.h.handoff.call_args.args[0]
                self.assertEqual(entry["id"], "app_store")
                self.assertFalse(entry.get("native_surface"))
                self.h.handoff.reset_mock()
                self.pump.assert_not_called()
                self.h.warning.assert_not_called()

    def test_native_badge_and_version_approval_are_separate(self):
        with (
            patch.object(surface, "trusted", return_value=True),
            patch.object(surface.os, "access", return_value=True),
        ):
            self.assertEqual(ui._route({"id": "app_store", "managed": False}), "trial")
            self.assertEqual(ui._route({"id": "photos", "managed": False}), "trial")
            self.assertFalse(ui._route({"id": "unaudited", "managed": False}))
            (self.state / "disable-settings-surface").touch()
            self.assertFalse(ui._route({"id": "app_store", "managed": False}))

    def test_installed_sdk_uses_managed_client_for_tap_and_hold(self):
        self.sdk_ready.return_value = True
        with (
            patch.object(main, "verified", return_value=True) as verify,
            patch.object(surface, "adapter", side_effect=AssertionError("unexpected legacy route")),
        ):
            for name in self.NATIVE_APPS:
                item = dict(self.item, id=name, managed=True)
                self.h.index[name] = item
                for hold in (False, True):
                    with self.subTest(app=name, hold=hold):
                        self.h.hosted.reset_mock()
                        verify.reset_mock()
                        self.h.choose(name, exclusive=hold)
                        verify.assert_called_once_with(name)
                        self.h.hosted.assert_called_once_with(item)
        self.h.warning.assert_not_called()
        self.h.handoff.assert_not_called()
        self.pump.assert_not_called()

    def test_legacy_native_routes_open_on_first_tap_and_bypass_on_hold(self):
        camera = SimpleNamespace(available=Mock(return_value=True), visit=Mock())
        with (
            patch.dict(sys.modules, {"camera_surface": camera}),
            patch.object(surface, "visit") as store,
        ):
            for name in self.NATIVE_APPS:
                with self.subTest(app=name):
                    backend = store if name == "app_store" else camera.visit
                    backend.reset_mock()
                    item = dict(self.item, id=name)
                    self.h.index[name] = item
                    self.registry.return_value = [item]
                    self.h.choose(name)
                    self.assertIsNone(self.h.confirm)
                    backend.assert_called_once_with(self.h, main.update_status, name)
                    self.h.handoff.assert_not_called()
                    entry, kind = self.h.ui.transition.call_args.args[:2]
                    self.assertEqual(kind, "loading")
                    self.assertTrue(entry["native_surface"])
                    self.assertTrue(entry["notice"])
                    self.h.choose(name, exclusive=True)
                    self.h.handoff.assert_called_once_with(dict(item, managed=False, compat=True))
                    self.h.handoff.reset_mock()
                    backend.assert_called_once()

    def test_custom_channel_requires_a_matching_validator(self):
        launcher = Mock()
        for changes in (
            {"launcher": launcher},
            {"permitted": lambda a: True},
            {"launcher": launcher, "permitted": lambda a: False},
        ):
            with self.assertRaises(RuntimeError):
                surface.visit(self.h, Mock(), "detector", **changes)
        self.pump.assert_not_called()
        self.touch.close.assert_not_called()
        kernel = Mock(return_value=True)
        self.pump.side_effect = lambda *args, **kw: {"frames": 1}
        surface.visit(self.h, Mock(), "detector", launcher=launcher, permitted=kernel)
        kernel.assert_called_once_with("detector")
        self.assertIs(self.pump.call_args.kwargs["launcher"], launcher)
        self.assertEqual(self.pump.call_args.kwargs["app"], "detector")

    def test_failed_launch_recovers_without_replay(self):
        self.pump.side_effect = TimeoutError()
        self.choose()
        self.pump.assert_called_once()
        self.h.warning.assert_called_once_with(self.item)
        self.h.handoff.assert_not_called()
        self.assertFalse(self.h.ending)
        self.assertIs(self.h.screen, self.screen)
        self.assertTrue(self.h.wait_lift)

    def test_official_switch_request_left_alone(self):
        def forward(*args, **kw):
            self.request.touch()
            return {"frames": 2}

        self.pump.side_effect = forward
        self.choose()
        self.assertTrue(self.request.exists())
        self.assertTrue(self.h.ending)
        self.maix.touchscreen.TouchScreen.assert_not_called()
        self.h.home.assert_not_called()

    def test_process_fixed_private_namespace_and_minimal_environment(self):
        import subprocess

        with patch.object(subprocess, "Popen") as child, patch.object(surface, "STAGED", False):
            for bad in ("smoke", "offline", "other"):
                with self.assertRaises(ValueError):
                    surface.launch(bad, 18, 19)
            child.assert_not_called()
            surface.launch("live", 18, 19)
            args, kw = child.call_args
            self.assertEqual(
                args[0],
                [
                    str(Path("/usr/bin/unshare")),
                    "--mount",
                    "--propagation",
                    "private",
                    "--",
                    str(surface.PREPARE),
                    "live",
                    "18",
                    "19",
                    "settings",
                    surface.PROFILES["settings"][1],
                ],
            )
            self.assertEqual(kw["pass_fds"], (18, 19))
            self.assertTrue(kw["close_fds"])
            self.assertEqual(set(kw["env"]), {"PATH", "LANG"})

    def test_loading_surface_shows_notice_without_hit_targets(self):
        desk = ui.Desktop()
        desk.draw([self.item])
        entry = dict(self.item, native_surface=True)
        with patch.object(ui, "_center", wraps=ui._center) as render:
            notice = "商店会联网。"
            page = desk.transition(entry, "loading", notice)
        self.assertEqual(page.size, (640, 480))
        self.assertIn(notice, [call.args[3] for call in render.call_args_list])
        self.assertEqual(desk._hits, [])


class FrameProtocol(unittest.TestCase):
    """Real mapping and frame reads, simulated Linux descriptors on Windows."""

    def setUp(self):
        def begin(scope):
            self.addCleanup(scope.stop)
            return scope.start()

        self.file = tempfile.TemporaryFile()
        self.addCleanup(self.file.close)
        begin(
            patch.dict(
                sys.modules,
                {
                    "fcntl": SimpleNamespace(
                        fcntl=Mock(), F_ADD_SEALS=1, F_SEAL_SHRINK=2, F_SEAL_GROW=4, F_SEAL_SEAL=8
                    )
                },
            )
        )
        begin(
            patch.object(
                os, "memfd_create", create=True, side_effect=lambda *a: os.dup(self.file.fileno())
            )
        )
        begin(patch.object(os, "MFD_CLOEXEC", 1, create=True))
        begin(patch.object(os, "MFD_ALLOW_SEALING", 2, create=True))
        begin(patch.object(socket, "AF_UNIX", 1, create=True))
        begin(patch.object(socket, "SOCK_SEQPACKET", 5, create=True))
        self.channel = MagicMock()
        self.peer = MagicMock()
        self.peer.fileno.return_value = 14
        begin(patch.object(socket, "socketpair", return_value=(self.channel, self.peer)))
        self.launcher = Mock()
        self.proc = self.launcher.return_value
        self.proc.poll.return_value = 0
        self.proc.wait.return_value = 0
        self.render = Mock()

    def test_blank_frame_is_skipped_and_exact_rgb_delivered(self):
        packets = iter((b"I", b"R", b"color", b"E"))

        def recv(_):
            op = next(packets)
            if op == b"color":
                os.lseek(self.file.fileno(), 0, os.SEEK_SET)
                os.write(self.file.fileno(), b"\x05\x06\x07")
                return b"R"
            return op

        self.channel.recv.side_effect = recv
        result = surface.pump("live", self.render, app="detector", launcher=self.launcher)
        self.assertEqual(result["frames"], 1)
        self.assertEqual(self.channel.sendall.call_count, 3)
        self.assertEqual(self.render.call_args.args[0][:3], b"\x05\x06\x07")
        self.assertEqual(len(self.render.call_args.args[0]), 640 * 480 * 3)
        self.assertEqual(self.launcher.call_args.args[2:], (14, False))
        self.proc.terminate.assert_not_called()

    def test_native_channel_rejects_touch_and_invalid_handshakes(self):
        for packets in ((b"R",), (b"I", b"I"), (b"I", b"T"), (b"I", b"QQ")):
            with self.subTest(packets=packets):
                self.channel.recv.side_effect = packets
                self.proc.poll.return_value = None
                with self.assertRaisesRegex(RuntimeError, "unexpected video message"):
                    surface.pump("live", self.render, launcher=self.launcher)
        self.render.assert_not_called()
        self.assertEqual(self.proc.terminate.call_count, 4)


if __name__ == "__main__":
    unittest.main()
