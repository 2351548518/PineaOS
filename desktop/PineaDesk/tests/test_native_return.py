"""Resource lifecycle tests with no Maix hardware or system writes."""

from pathlib import Path
import sys, unittest, tempfile
from unittest.mock import patch, Mock
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import native_return as bridge


class FastVisit(unittest.TestCase):
    def setUp(self):
        # Model a restored factory installation independently of /opt on the
        # test machine. SDK-specific tests opt into the installed route.
        self.sdk_ready = self.start(patch("session.sdk_ready", return_value=False))
        mod = SimpleNamespace(key=Mock(), comm=Mock(), display=Mock(), touchscreen=Mock())
        self.mod = mod
        self.start(patch.dict(sys.modules, {"maix": mod}))
        self.tmp = Path(self.enter_tmp())
        self.start(patch.object(bridge, "STATE", self.tmp))
        self.start(patch.object(bridge, "NEXT", self.tmp / "next"))
        self.start(patch.object(bridge, "enabled", return_value=False))
        self.start(patch.object(bridge, "supported", return_value=True))
        self.start(patch.object(bridge.pacing, "snapshot", return_value={"available": 250}))
        self.start(patch.object(bridge.pacing, "coalesce_listener", return_value=False))
        self.release = self.start(patch.object(bridge, "released", return_value=True))
        self.launch = self.start(patch.object(bridge.subprocess, "Popen"))
        self.host = Mock()
        self.host.touch_wait_fd = 41
        self.host.find_touch_fd.return_value = None
        self.child = self.launch.return_value.__enter__.return_value
        self.child.wait.return_value = 0

    def enter_tmp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return directory.name

    def start(self, scope):
        self.addCleanup(scope.stop)
        return scope.start()

    def test_gates(self):
        self.assertFalse(bridge.eligible())
        (self.tmp / "inflight").touch()
        self.assertTrue(bridge.eligible())
        with patch.object(bridge, "enabled", return_value=True):
            self.assertFalse(bridge.eligible())
        with patch.object(bridge.pacing, "snapshot", return_value={"available": 148}):
            self.assertFalse(bridge.eligible())
        (self.tmp / "next").touch()
        self.assertFalse(bridge.eligible())

    def test_busy_does_not_dispatch(self):
        self.release.return_value = False
        self.assertFalse(bridge.visit(self.host, Mock()))
        self.launch.assert_not_called()
        self.mod.display.Display.assert_not_called()
        self.assertTrue(self.host.ending)

    def test_nonzero_no_replay(self):
        self.child.wait.return_value = 1
        self.assertFalse(bridge.visit(self.host, Mock()))
        self.launch.assert_called_once()
        self.mod.display.Display.assert_not_called()

    def test_request_passes_to_launcher(self):
        def finish():
            (self.tmp / "next").touch()
            return 0

        self.child.wait.side_effect = finish
        self.assertFalse(bridge.visit(self.host, Mock()))
        self.launch.assert_called_once()
        self.mod.display.Display.assert_not_called()
        self.assertTrue((self.tmp / "next").is_file())

    def test_order(self):
        def finish():
            self.assertIsNone(self.host.touch)
            self.assertIsNone(self.host.touch_wait_fd)
            self.assertIsNone(self.host.screen)
            self.assertTrue(self.host.ending)
            self.mod.display.Display.assert_not_called()
            self.mod.key.rm_default_listener.assert_called_once()
            return 0

        self.child.wait.side_effect = finish
        report = Mock()
        with patch.object(bridge.os, "listdir", return_value=[]):
            self.assertTrue(bridge.visit(self.host, report))
        self.assertFalse(self.host.ending)
        self.assertIs(self.host.screen, self.mod.display.Display.return_value)
        self.assertTrue(self.host.wait_lift)
        self.mod.key.add_default_listener.assert_called_once()
        self.host.home.assert_called_once()
        self.assertIsNone(self.host.touch_wait_fd)
        self.assertEqual(self.release.call_count, 2)

    def test_never_reopen_busy_vo(self):
        self.release.side_effect = [True, False]
        self.assertFalse(bridge.visit(self.host, Mock()))
        self.launch.assert_called_once()
        self.mod.display.Display.assert_not_called()

    def test_installed_sdk_keeps_system_pages_in_renderer_for_tap_and_hold(self):
        import main

        self.sdk_ready.return_value = True
        h = main.Host.__new__(main.Host)
        h.screen, h.app, h.handoff, h.warning = Mock(), Mock(), Mock(), Mock()
        h.index = {}
        sdk = SimpleNamespace(visit=Mock())
        with (
            patch.dict(sys.modules, {"pinea_runtime": sdk}),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(bridge, "visit") as legacy,
            patch("system_pages.visit") as fallback,
        ):
            for name in ("settings", "photos"):
                item = {"id": name, "name": name, "managed": False}
                h.index[name] = item
                for hold in (False, True):
                    with self.subTest(app=name, hold=hold):
                        sdk.visit.reset_mock()
                        h.choose(name, exclusive=hold)
                        sdk.visit.assert_called_once_with(h, main.update_status, item)
            legacy.assert_not_called()
            fallback.assert_not_called()
        self.launch.assert_not_called()
        h.handoff.assert_not_called()
        h.warning.assert_not_called()
        h.app.switch_app.assert_not_called()

    def test_official_shortcut_revalidates_target_and_skips_overlay(self):
        import main

        h = main.Host.__new__(main.Host)
        h.app = Mock()
        h.follow_once = Mock()
        h.standby = Mock()
        h.switch_card = None
        item = dict(id="o5_harness", name="O5 Harness", firmware_id="map_omni_cam2", compat=True)
        h.index = {item["id"]: item}
        marker = self.tmp / "next"
        h.app.switch_app.side_effect = lambda name: marker.touch()
        with (
            patch.object(main, "NEXT", marker),
            patch.object(main, "list_apps", return_value=[item]),
            patch.object(main, "update_status"),
            patch("overview.record") as record,
            patch("retained.try_visit") as retained,
        ):
            with self.assertRaises(RuntimeError):
                h.handoff(dict(item, firmware_id="camera"))
            h.app.switch_app.assert_not_called()
            h.handoff(item)
            h.app.switch_app.assert_called_once_with("map_omni_cam2")
            record.assert_called_once_with(main.STATE, "o5_harness")
            h.follow_once.assert_not_called()
            retained.assert_not_called()

    def test_legacy_settings_short_tap_only_and_fallback(self):
        import main

        h = main.Host.__new__(main.Host)
        h.ui = Mock()
        h.paint = Mock()
        h.standby = Mock(spare=None)
        h.app = Mock()
        h.index = {"settings": {"id": "settings", "name": "测试", "managed": False}}
        h.ending = False
        h.error = False
        h.home = Mock()
        h.follow_once = Mock()

        def dispatch(_):
            (self.tmp / "next").touch()

        h.app.switch_app.side_effect = dispatch
        # The staged Linux host may have a usable native surface. This case
        # explicitly tests the older handoff with neither adapter available.
        with (
            patch("settings_surface.adapter", return_value=(None, None)),
            patch("retained.try_visit", return_value=False),
            patch.object(main, "STATE", self.tmp),
            patch.object(main, "read_ahead"),
            patch.object(main, "NEXT", self.tmp / "next"),
            patch.object(main, "list_apps", return_value=list(h.index.values())),
            patch.object(main, "update_status"),
            patch.object(bridge, "visit") as visit,
        ):
            (self.tmp / "inflight").touch()
            h.confirm = None
            h.choose("settings")
            self.assertIsNone(h.confirm)
            visit.assert_called_once()
            h.app.switch_app.assert_not_called()
            h.choose("settings", exclusive=True)
            self.assertIsNone(h.confirm)
            visit.assert_called_once()
            h.app.switch_app.assert_called_once_with("settings")

    def test_compat_launch_rechecks_registry_before_switching(self):
        import main

        h = main.Host.__new__(main.Host)
        h.ui, h.app, h.paint, h.warning = Mock(), Mock(), Mock(), Mock()
        h.standby = Mock(spare=None)
        h.confirm = None
        h.error = h.ending = False
        item = {"id": "settings", "name": "设置", "managed": False}
        h.index = {"settings": item}
        with (
            patch.object(main, "read_ahead"),
            patch.object(main, "NEXT", self.tmp / "next"),
            patch.object(main, "list_apps", return_value=[dict(item, name="changed")]),
            patch.object(bridge, "visit") as visit,
        ):
            h.choose("settings", exclusive=True)
            visit.assert_not_called()
            h.app.switch_app.assert_not_called()
            h.warning.assert_called_once_with(item)
            self.assertIsNone(h.confirm)
            self.assertFalse(h.ending)

    def test_physical_channel_release(self):
        p = self.tmp / "layers"
        p.write_text("---- layer0 info ----")
        with (
            patch.object(bridge, "VO", p),
            patch.object(Path, "iterdir", return_value=[Path("display")]),
        ):
            self.assertFalse(bridge.free())
            p.write_text("no active layers")
            with patch.object(bridge.os, "readlink", return_value=bridge.TOUCH):
                self.assertFalse(bridge.free())
            with patch.object(bridge.os, "readlink", return_value="/dev/null"):
                self.assertTrue(bridge.free())


if __name__ == "__main__":
    unittest.main()
