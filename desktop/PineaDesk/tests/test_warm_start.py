import sys, unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import session, main, system_pages


class Warm(unittest.TestCase):
    def setUp(self):
        # visit_system may temporarily prepend the optional SDK import path.
        self.addCleanup(setattr, sys, "path", sys.path[:])

    def test_missing_runtime_fallback(self):
        with (
            patch.object(session, "sdk_ready", return_value=True),
            patch.dict(sys.modules, {"pinea_runtime": None}),
            patch.object(system_pages, "visit") as fallback,
        ):
            host = Mock(ending=False, flow=None, wait_lift=False)
            item = {"id": "settings"}
            main.visit_system(host, item)
            fallback.assert_called_once_with(host, main.update_status, item)
            self.assertTrue(host.wait_lift)

    def test_unloadable_app(self):
        for err in (AttributeError(), OSError(), ImportError(), SyntaxError()):
            module = Mock()
            module.visit.side_effect = err
            with (
                self.subTest(error=type(err).__name__),
                patch.object(session, "sdk_ready", return_value=True),
                patch.dict(sys.modules, {"pinea_runtime": module}),
                patch.object(system_pages, "visit") as fallback,
            ):
                host = Mock(ending=False, flow=None, wait_lift=False)
                item = {"id": "photos"}
                main.visit_system(host, item)
                fallback.assert_called_once_with(host, main.update_status, item)
                module.visit.assert_called_once_with(host, main.update_status, item)
                self.assertTrue(host.wait_lift)

    def test_targeted_photo_never_falls_back_to_browsing_library(self):
        for ready in (True, False):
            module = Mock()
            module.visit.side_effect = OSError("SDK load failed")
            with (
                self.subTest(ready=ready),
                patch.object(session, "sdk_ready", return_value=ready),
                patch.dict(sys.modules, {"pinea_runtime": module}),
                patch.object(system_pages, "visit") as fallback,
            ):
                host = Mock(ending=False, flow=object())
                with self.assertRaises(OSError if ready else RuntimeError):
                    main.visit_system(host, {"id": "photos"})
                self.assertEqual(module.visit.call_count, int(ready))
                fallback.assert_not_called()

    def test_scope(self):
        with patch.object(session, "sdk_ready", return_value=True):
            for item in ("human_pose", "map_ocr_cam2", "usb_pose_mario", "rtmp_live", "speech"):
                self.assertTrue(session.warmable(item))
            for item in ("scan_qrcode", "settings", "photos", "yoloworld", "../other"):
                self.assertFalse(session.warmable(item))
        with patch.object(session, "sdk_ready", return_value=False):
            for item in session.SDK_PAGES - set(session.ALLOWED):
                self.assertFalse(session.warmable(item))
            self.assertTrue(session.warmable("benchmark"))

    def test_changed_app_never_gets_spare(self):
        client = session.Session(None)
        client.sock = Mock()
        with (
            patch.object(session, "verified", return_value=False),
            patch.object(session, "sdk_ready", return_value=True),
        ):
            with self.assertRaises(ValueError):
                client.wake("human_pose")
            client.sock.sendall.assert_not_called()

    def test_one_shot(self):
        spare = session.Session(None)
        spare.sock = Mock()
        pool = session.Standby()
        pool.spare = spare
        with (
            patch.object(session, "verified", return_value=True),
            patch.object(session, "sdk_ready", return_value=True),
        ):
            self.assertIs(pool.take("human_pose"), spare)
            self.assertIsNone(pool.spare)
            with self.assertRaises(ValueError):
                spare.wake("human_pose")
            with self.assertRaises(ValueError):
                pool.park(spare)
            spare.sock.sendall.assert_called_once_with(b"human_pose")


if __name__ == "__main__":
    unittest.main()
