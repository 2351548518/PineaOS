"""No hardware, network, key or production database. Includes manual entry and approvals."""

import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel
from gestures import validate, coordinate, path_for, dispatch, EV
import background
import gestures
import gesture_runner


class Screen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, new in [("UI", self.root), ("TALK", self.root / "talk.json")]:
            p = patch.object(background, name, new)
            p.start()
            self.addCleanup(p.stop)

        def api(path, **kw):
            if path == "timeline":
                return dict(session=dict(id="1", name="示例"), key="no", events=[], jobs=[])
            if path == "background":
                return dict(memory_kb=5012, jobs=[], recent=[])
            if path == "tasks":
                return dict(jobs=[])
            raise ValueError("unexpected " + path)

        self.ui = Panel(api)
        self.ui.apps = {"benchmark": "跑分"}
        self.ui.render()

    def test_coordinates(self):
        self.assertEqual(coordinate(182, 371), (108, 182))
        self.assertEqual(path_for([228, 266, 380, 266])[-1], (213, 380))
        for row in ([640, 20], [-1, 300], [38, 480], [590, 426], [100, 100, 633, 474]):
            self.assertRaises(ValueError, validate, "benchmark", [row])
        self.assertRaises(ValueError, validate, "settings", [[8, 8]])
        self.assertRaises(ValueError, validate, "imu_ahrs", [[630, 465]])
        self.assertRaises(ValueError, validate, "benchmark", [[8, 8]] * 11)
        # Narrow corner between two interpolation samples.
        self.assertRaises(ValueError, validate, "benchmark", [[262, 474, 637, 99]])
        self.assertRaises(ValueError, validate, "ocr", [[12, 34, 10**400, 16]])

    def test_target_catalog(self):
        blocked = (
            "settings",
            "app_store",
            "camera",
            "photos",
            "map_vision_cam2",
            "modelbest_update",
            "scan_qrcode",
            "face_recognizer",
            "usb_hand_ctrl",
            "mouse",
            "webrtc_stream",
            "rtmp_live",
            "rtsp_stream",
            "http_file_browser",
            "desktop_monitor",
            "unknown",
            "ocr/../settings",
        )
        p = self.ui
        p.apps = dict.fromkeys(blocked, "禁用")
        for target in blocked:
            self.assertRaises(ValueError, validate, target, [[4, 5]])
            self.assertRaises(ValueError, p.handle, "center:target:" + target)
        p.handle("center:choose")
        p.render()

        def targets():
            return [k.split(":")[-1] for _, k in p.actions if str(k).startswith("center:target:")]

        self.assertFalse(targets())
        p.apps.update(gestures.TARGETS)
        visited = []
        for _ in range(3):
            p.render()
            self.assertEqual(len(targets()), 6)
            visited.extend(targets())
            p.tap(506, 433)
        self.assertEqual(visited, list(gestures.TARGETS))
        for k in visited:
            if k == "benchmark":
                self.assertRaises(ValueError, validate, k, [[12, 26], [90, 100, 210, 142]])
                self.assertTrue(validate(k, gestures.PRESETS["mode"][2]))
            else:
                self.assertTrue(validate(k, [[12, 26], [90, 100, 210, 142]]))
        del p.apps["face_emotion"]
        p.render()
        self.assertEqual(len(targets()), 5)
        self.assertNotIn("face_emotion", targets())

    def test_camera_confirmation_and_pagination(self):
        p = self.ui
        p.apps.update(gestures.TARGETS)
        p.handle("center:choose")
        p.render()
        p.tap(510, 437)
        p.render()
        p.tap(140, 241)
        p.render()
        self.assertEqual(p.item["target"], "ocr")
        for i in range(4):
            p.canvas_drag(130 + i * 60, 223, 0, 0)
        self.assertRaises(ValueError, p.handle, "center:go")
        p.handle("center:preview")
        with patch.object(p, "text", wraps=p.text) as write:
            p.render()
            self.assertTrue(any("会开启相机" in str(v.args[2]) for v in write.call_args_list))
            self.assertRaises(ValueError, p.handle, "center:go")
            self.assertIsNone(p.tap(380, 440))
            p.render()
            self.assertTrue(any(v.args[2] == "确认开相机并执行" for v in write.call_args_list))
        p.background_seconds = 5
        self.assertRaises(ValueError, p.handle, "center:go")
        p.background_seconds = 0
        self.assertEqual(p.tap(385, 440), "gesture:ocr")
        del p.apps["ocr"]
        self.assertRaises(ValueError, p.handle, "center:go")

    def test_foreground_identity(self):
        matches = gesture_runner.matches
        cwd = "/maixapp/apps/ocr"
        py = "/usr/local/bin/python3.11"
        self.assertTrue(matches("ocr", cwd, py, ["python", "-B", "./main.py"]))
        self.assertTrue(matches("ocr", "/", py, ["python", cwd + "/main.py"]))
        self.assertTrue(matches("detector", "/", "/maixapp/apps/detector/detector", []))
        self.assertFalse(matches("ocr", cwd, py, ["python", "-c", "pass", cwd + "/main.py"]))
        self.assertFalse(matches("ocr", "/", py, ["python", "/launch.py", cwd + "/main.py"]))
        self.assertFalse(matches("ocr", cwd, "/launcher", ["launcher", cwd + "/main.py"]))
        self.assertFalse(matches("ocr", cwd, py, ["python", "../settings/main.py"]))
        with patch.object(gesture_runner, "holder", return_value={125, 126}):
            self.assertIsNone(gesture_runner.only("ocr"))

    def test_desk_observation_does_not_grant_control(self):
        cases = (
            (
                "pinea_desk",
                "/maixapp/apps/launcher",
                "/usr/local/bin/python3.11",
                ["python3", "-I", "-B", "/maixapp/apps/pinea_desk/main.py", "--home"],
            ),
            (
                "minicpm_go",
                "/maixapp/apps/minicpm_go",
                "/usr/local/bin/python3",
                ["python3", "main.py"],
            ),
            ("settings", "/", "/maixapp/apps/settings/settings", []),
            ("launcher", "/", "/maixapp/apps/launcher/launcher", []),
            ("launcher", "/", "/maixapp/apps/launcher/launcher.pineadesk-original", []),
        )
        for name, cwd, exe, argv in cases:
            self.assertTrue(gesture_runner.matches(name, cwd, exe, argv))
            self.assertNotIn(name, gestures.TARGETS)
            self.assertRaises(ValueError, validate, name, [[4, 5]])
            with patch.object(gesture_runner, "holder") as holder:
                self.assertRaises(ValueError, gesture_runner.run, name, [[4, 5]], lambda *a: None)
                holder.assert_not_called()
        self.assertFalse(
            gesture_runner.matches("launcher", "/", "/maixapp/apps/launcher/launcher.fake", [])
        )
        self.assertFalse(
            gesture_runner.matches("pinea_desk", "/", "/maixapp/apps/launcher/launcher", [])
        )

    def test_manual_takeover_aborts_before_first_touch(self):
        who = (200, 42)
        with (
            patch.object(gesture_runner, "only", return_value=who),
            patch.object(gesture_runner, "identity", return_value=who),
            patch.object(gesture_runner, "verify"),
            patch.object(gesture_runner, "pressed", return_value=True),
            patch("builtins.open"),
            patch.object(gesture_runner, "dispatch") as dispatch,
        ):
            with self.assertRaisesRegex(ValueError, "手动接管"):
                gesture_runner.run("ocr", [[40, 50]], lambda *a: None)
            dispatch.assert_not_called()

    def test_loss_of_owner_lifts_contact(self):
        with (
            patch.object(gestures, "pressed", return_value=False),
            patch.object(gestures.time, "sleep"),
            tempfile.TemporaryFile() as f,
        ):
            allowed = iter((True, False))
            with self.assertRaises(ValueError):
                dispatch(f.fileno(), [(212, 220), (212, 221)], 0.1, lambda: next(allowed))
            f.seek(0)
            packets = [e[2:] for e in EV.iter_unpack(f.read())]
            self.assertEqual(packets[-3:], [(3, 57, -1), (1, 330, 0), (0, 0, 0)])

    def test_approval(self):
        p = self.ui
        p.handle("功能")
        p.render()
        p.tap(284, 117)
        p.render()
        self.assertEqual(p.page, "屏幕操作")
        p.tap(323, 95)
        p.render()
        self.assertEqual(p.page, "固定手势")
        p.tap(145, 187)
        p.render()
        self.assertEqual(p.page, "操作确认")
        self.assertEqual(p.tap(362, 437), "gesture:benchmark")
        p.tap(108, 444)
        self.assertEqual(p.page, "固定手势")

    def test_draw_save(self):
        p = self.ui
        p.handle("center:target:benchmark")
        p.render()
        self.assertRaises(ValueError, p.canvas_drag, 220, 234, 135, -20)
        p.apps["imu_ahrs"] = "姿态解算"
        p.handle("center:target:imu_ahrs")
        p.render()
        p.canvas_drag(220, 234, 135, -20)
        p.canvas_drag(122, 83, 0, 0)
        expected = p.item["steps"][:]
        p.handle("center:save")
        p.handle("center:clear")
        p.handle("center:reload")
        self.assertEqual(p.item["steps"], expected)
        p.handle("center:preview")
        p.render()
        p.handle("center:discard")
        self.assertEqual(p.item["steps"], expected)

    def test_talk_requires_confirmation(self):
        p = self.ui
        p.handle("后台中心")
        p.render()
        with patch.object(background, "launch") as launch:
            self.assertIsNone(p.tap(530, 100))
            p.render()
            self.assertEqual(p.page, "后台语音")
            self.assertEqual(p.tap(441, 429), "start-bg")
            launch.assert_not_called()

    def test_does_not_send_to_another_app(self):
        with (
            patch.object(gesture_runner, "only", return_value=None),
            patch("builtins.open") as device,
        ):
            with self.assertRaises(ValueError):
                gesture_runner.run("benchmark", [[11, 13]], lambda *a: None, wait=0)
            device.assert_not_called()

    def test_background_permissions_and_timeout(self):
        from live import BUSY

        with patch.object(background.subprocess, "run") as run:
            run.return_value.returncode = 0
            background.launch(background.ENGINE, ["background.py", "supervise"])
            cmd = run.call_args.args[0]
            self.assertIn("ReadWritePaths=" + str(BUSY.parent), cmd)
            self.assertNotIn("ReadWritePaths=/var/lib/minicpm-go", cmd)
            self.assertIn("ProtectSystem=strict", cmd)
            background.launch(background.GESTURE, ["gesture_runner.py"])
            self.assertNotIn("ReadWritePaths=" + str(BUSY.parent), run.call_args.args[0])
        with (
            patch.object(background, "launch"),
            patch.object(background.time, "sleep"),
            patch.object(background, "stop_session") as stop,
        ):
            self.assertRaises(ValueError, background.start_talk)
            stop.assert_called_once_with(background.ENGINE)

    @unittest.skipUnless(Path("/proc/self/stat").exists(), "Linux procfs")
    def test_stale_talk_pid(self):
        rec = {"pid": os.getpid(), "until": background.time.monotonic() + 60, "start": "old"}
        background.save(background.TALK, rec)
        self.assertEqual(background.remaining(), 0)
        rec["start"] = background.proc_start(Path("/proc/self"))
        background.save(background.TALK, rec)
        self.assertGreater(background.remaining(), 0)


if __name__ == "__main__":
    unittest.main()
