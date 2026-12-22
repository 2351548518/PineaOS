"""Rendering stays independent of how the host launches an application."""

import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]
import desktop_ui as ui
import session
import main
from tiles import sheet_data


class TrialMode(unittest.TestCase):
    def setUp(self):
        self.desk = ui.Desktop()
        self.desk.clock = lambda: datetime(2026, 12, 19, 11, 8)
        self.entries = [
            dict(id=key, name="试用", icon="", managed=False) for key in session.EXPERIMENTAL
        ]

    def test_marks_reflect_verified_versions(self):
        self.assertEqual(len(self.entries), 23)
        self.assertTrue(set(session.EXPERIMENTAL) <= ui.NOTICES.keys())
        for row in self.entries:
            with self.subTest(app=row["id"]), patch.object(session, "verified", return_value=True):
                self.assertEqual(ui._route(row), "trial")
                self.assertLess(ui._font(19).getlength(ui.NOTICES[row["id"]]), 530)
            with patch.object(session, "verified", return_value=False):
                self.assertIs(ui._route(row), False)
        with patch("settings_surface.has_badge", return_value=False):
            self.assertIs(ui._route(dict(id="settings", managed=False)), False)
        with patch("settings_surface.has_badge", return_value=True):
            self.assertEqual(ui._route(dict(id="settings", managed=False)), "trial")
        self.assertIs(ui._route(dict(id="minicpm_go", managed=True)), True)

    def test_host_change_invalidates_cache_without_touch_reassignment(self):
        apps = self.entries[:3]
        with (
            TemporaryDirectory() as path,
            patch.object(session, "verified", return_value=True) as allowed,
        ):
            for name, data in sheet_data(apps):
                (Path(path) / name).write_bytes(data)
            self.desk.sheets = Path(path)
            image = self.desk.draw(apps)
            hits = self.desk._hits.copy()
            self.assertEqual(self.desk.tap(90, 170), apps[0]["id"])
            key = ui._sheet_key(apps, 0, 1)
            allowed.return_value = False
            self.assertNotEqual(key, ui._sheet_key(apps, 0, 1))
            fallback = self.desk.draw(apps)
            self.assertEqual(image.tobytes(), fallback.tobytes())
            self.assertEqual(hits, self.desk._hits)
            self.assertEqual(self.desk.tap(90, 170), apps[0]["id"])

    def test_loading_notice_does_not_offer_a_second_action(self):
        self.desk.draw(self.entries, 1)
        for row in self.entries:
            with self.subTest(app=row["id"]):
                notice = ui.NOTICES[row["id"]]
                screen = self.desk.transition(row, "loading", notice)
                self.assertEqual(screen.size, (640, 480))
                self.assertEqual(self.desk._hits, [])
                self.assertIsNone(self.desk.tap(246, 414))
                self.assertIsNone(self.desk.tap(458, 414))

    def test_resource_clients_launch_directly_and_recheck_version(self):
        h = main.Host.__new__(main.Host)
        h.ui = Mock(settings=False)
        h.index = {
            key: dict(id=key, name=key, managed=True, icon="") for key in session.RESOURCE_CLIENTS
        }
        h.standby = Mock(spare=None)
        h.error = False
        h.paint = Mock()
        with patch.object(main, "read_ahead"), patch.object(main, "verified") as verified:
            for key in sorted(h.index):
                with self.subTest(app=key):
                    h.home, h.hosted, h.handoff, h.warning = Mock(), Mock(), Mock(), Mock()
                    h.confirm = None
                    verified.return_value = True
                    h.choose(key)
                    h.hosted.assert_called_once_with(h.index[key])
                    h.handoff.assert_not_called()
                    self.assertIsNone(h.confirm)
                    verified.return_value = False
                    h.choose(key)
                    h.hosted.assert_called_once()
                    h.handoff.assert_not_called()
                    h.warning.assert_called_once_with(h.index[key])
                    self.assertIsNone(h.confirm)

    def test_managed_go_long_press_cannot_bypass_verification_without_sdk(self):
        h = main.Host.__new__(main.Host)
        h.ui = Mock(settings=False)
        item = dict(id="minicpm_go", name="Go", managed=True, icon="")
        h.index = {item["id"]: item}
        h.hosted, h.handoff, h.warning = Mock(), Mock(), Mock()
        h.confirm = None
        with (
            patch.object(session, "sdk_ready", return_value=False),
            patch.object(main, "verified", side_effect=[True, False]) as verify,
            patch("settings_surface.adapter", side_effect=AssertionError("unexpected surface")),
        ):
            h.choose("minicpm_go", exclusive=True)
            h.hosted.assert_called_once_with(item)
            h.warning.assert_not_called()
            h.choose("minicpm_go", exclusive=True)
            h.hosted.assert_called_once()
            h.warning.assert_called_once_with(item)
            self.assertEqual(verify.call_count, 2)
            h.handoff.assert_not_called()
            self.assertIsNone(h.confirm)

    def test_without_sdk_long_press_uses_compat_for_legacy_apps(self):
        h = main.Host.__new__(main.Host)
        h.ui = Mock(settings=False)
        h.index = {
            key: dict(id=key, name=key, managed=True, icon="")
            for key in ("camera", "settings", "photos", "minicpm_go", *session.RESOURCE_CLIENTS)
        }
        # Only an explicitly restored, unmanaged Go has a compatibility path.
        h.index["minicpm_go"]["managed"] = False
        h.standby = Mock(spare=None)
        h.error = False
        h.paint = Mock()
        with (
            patch.object(main, "read_ahead"),
            patch.object(main, "verified", return_value=True),
            patch.object(session, "sdk_ready", return_value=False),
            patch("settings_surface.adapter", side_effect=AssertionError("unexpected surface")),
        ):
            for key in sorted(h.index):
                with self.subTest(app=key):
                    h.home, h.hosted, h.handoff, h.warning = Mock(), Mock(), Mock(), Mock()
                    h.confirm = None
                    h.choose(key, exclusive=True)
                    self.assertIsNone(h.confirm)
                    h.handoff.assert_called_once()
                    dispatched = h.handoff.call_args.args[0]
                    self.assertTrue(dispatched["compat"])
                    self.assertFalse(dispatched["managed"])
                    self.assertFalse(dispatched.get("native_surface"))
                    h.home.assert_not_called()
                    h.hosted.assert_not_called()
                    self.assertEqual(h.handoff.call_args.args[0]["id"], key)


if __name__ == "__main__":
    unittest.main()
