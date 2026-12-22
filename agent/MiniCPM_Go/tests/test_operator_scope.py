"""Registry, entry identity, chat shortcut and single-use approval. No cloud or real touches."""

from pathlib import Path
import json, os, sys, unittest
from unittest.mock import patch

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1] / "app"),
    str(Path(__file__).resolve().parent),
]
import background, gestures, gesture_runner, operator_scope as scope, test_screen

GOAL = "点击 NEXT 到第二页"


class OperatorScope(unittest.TestCase):
    def setUp(self):
        s = test_screen.Screen()
        s.setUp()
        self.addCleanup(s.doCleanups)
        self.p = s.ui
        self.root = s.root
        self.p.call = lambda *a, **kw: dict(key="yes")
        for k in (
            "benchmark",
            "guide_experiment",
            "settings",
            "map_ocr_cam2",
            "thermal_camera",
            "bad",
        ):
            d = self.root / k
            d.mkdir()
            (d / "main.py").write_text("print('sample')")
            with (self.root / "app.info").open("a", encoding="utf8") as f:
                f.write(
                    f"[{k}]\nname={k}\nexec=" + ("../main.py" if k == "bad" else "main.py") + "\n"
                )
        # PC tests also exercise boards whose fixtures are owned by a non-root test user.
        p = patch.object(scope, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(scope, "trusted", side_effect=self.fixture)
        p.start()
        self.addCleanup(p.stop)

    def fixture(self, path, directory=False):
        if path.is_symlink():
            raise ValueError("unknown")
        st = path.stat()
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def test_scope_bound_to_entry_and_pid_target(self):
        self.assertEqual(set(scope.catalog()), {"benchmark", "guide_experiment", "thermal_camera"})
        t = "guide_experiment"
        py = "/usr/local/bin/python3.13"

        def matches():
            return gesture_runner.matches(t, "/maixapp/apps/" + t, py, [py, "main.py"])

        self.assertFalse(matches())
        self.assertFalse(gestures.operator_target(t))
        item = scope.pin(t)
        with scope.allowed_scope(item):
            self.assertTrue(matches())
            self.assertFalse(gesture_runner.matches(t, "/", "/maixapp/apps/" + t + "/" + t, []))
            self.assertTrue(gestures.validate_operator(t, [12, 13]))
            self.assertRaises(ValueError, gestures.validate_operator, t, [480, 533])
            self.assertRaises(ValueError, gestures.validate, t, [[12, 13]])
            (self.root / t / "main.py").write_text("# changed")
            self.assertRaises(ValueError, scope.check_entry, t)
        self.assertFalse(matches())
        self.assertRaises(ValueError, scope.grant, item, GOAL)
        self.assertRaises(ValueError, scope.pin, "settings")

    def test_select_from_chat_and_confirm(self):
        p = self.p
        p.goto("消息操作", dict(body=GOAL, title="记录"))
        p.render()
        p.tap(521, 87)
        p.render()
        self.assertEqual(p.page, "自主操作")
        p.tap(510, 188)
        self.assertEqual(p.input_text, GOAL)
        p.handle("send")
        self.assertIn("未知程序", p.item["body"])
        self.assertRaises(ValueError, p.handle, "center:auto-run")
        p.render()
        while not p.item["at_end"]:
            p.tap(153, 350)
            p.render()
        self.assertRaises(ValueError, p.handle, "center:vision-run")
        p.background_seconds = 3
        self.assertRaises(ValueError, p.handle, "center:auto-run")
        p.background_seconds = 0
        self.assertEqual(p.tap(153, 350), "gesture:guide_experiment")
        with patch.object(background, "launch") as launch:
            background.start_gesture("guide_experiment", [], GOAL, p.item["approved_scope"])
            args = launch.call_args.args[1]
            self.assertNotIn(GOAL, str(args))
            request = json.loads(args[-1])
            self.assertTrue(request["operator"])
            path = self.root / request["grant"]
            item, goal = scope.consume(path.read_text("utf8"), "guide_experiment")
            self.assertEqual(goal, GOAL)
            self.assertEqual(item["target"], "guide_experiment")
            self.assertRaises(ValueError, scope.consume, path.read_text("utf8"), "benchmark")
            with patch.object(scope.time, "monotonic", return_value=10**10):
                self.assertRaises(
                    ValueError, scope.consume, path.read_text("utf8"), "guide_experiment"
                )

    def test_first_contact_reasserts_both_axes_in_one_packet(self):
        for point in ((241, 480), (0, 0), (479, 639)):
            packets = []
            with (
                patch.object(gestures, "pressed", return_value=False),
                patch.object(gestures.time, "sleep"),
                patch.object(
                    gestures, "frame", side_effect=lambda fd, events: packets.append(events)
                ),
            ):
                gestures.dispatch(5, [point], 0.15)
            self.assertEqual(len(packets), 2)
            for code, wanted in zip((53, 54), point):
                values = [v for kind, c, v in packets[0] if (kind, c) == (3, code)]
                self.assertEqual(values[-1], wanted)
                self.assertNotEqual(values[-2], wanted)
            self.assertIn((1, gestures.CONTACT, 0), packets[1])

    def test_permission_and_sensor_notice(self):
        p = self.p
        p.handle("屏幕操作")
        p.render()
        self.assertEqual(p.page, "屏幕操作")
        self.assertIn("center:auto-target:thermal_camera", [k for _, k in p.actions])
        p.tap(107, 268)
        p.input_text = GOAL
        p.handle("send")
        self.assertIn("开相机", p.item["button"])
        self.assertIn("MAP", p.item["body"])
        p.handle("back")
        self.assertEqual(p.page, "屏幕操作")
        self.assertRaises(ValueError, p.handle, "center:auto-run")
        self.assertRaises(ValueError, background.start_gesture, "guide_experiment", [], GOAL)
        self.assertRaises(
            ValueError,
            background.start_gesture,
            "benchmark",
            [],
            GOAL,
            scope.pin("guide_experiment"),
        )

    def test_second_channel_does_not_expand_control(self):
        self.assertRaises(ValueError, scope.pin, "map_ocr_cam2")
        self.assertRaises(ValueError, scope.pin, "../settings")
        self.assertRaises(ValueError, scope.grant, scope.pin("benchmark"), "请输入密码")
        with scope.allowed_scope(scope.pin("guide_experiment")):
            self.assertRaises(ValueError, gestures.validate_operator, "thermal_camera", [45, 78])
            self.assertRaises(ValueError, gestures.validate_operator, "benchmark", [570, 400])


if __name__ == "__main__":
    unittest.main()
