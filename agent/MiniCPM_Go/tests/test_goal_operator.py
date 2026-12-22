"""Pure visual planner regression. Tests use generated luminance screens only."""

from pathlib import Path
import json
import sys
import unittest
from unittest.mock import Mock, patch
from PIL import Image, ImageDraw

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1] / "app"),
    str(Path(__file__).resolve().parent),
]
import goal_operator as op
import goal_model_probe as demo

GOAL = "翻页到第 2 页"
DONE = '{"action":"done","scene":"navigation","evidence":"标题为第二页"}'
STOP = '{"action":"stop"}'


def action(row, **fields):
    obj = dict(
        action="tap" if len(row) == 2 else "swipe",
        points=row,
        label="NEXT",
        scene="navigation",
        evidence="当前第一页",
        expect="出现第二页",
    )
    if len(row) == 2 and all(type(n) == int for n in row):
        obj["cell"] = op.cell(*row)
    obj.update(fields)
    return json.dumps(obj, ensure_ascii=False)


def tagged(tag):
    data = json.loads(action([100, 200]))
    del data["points"], data["cell"]
    data["tag"] = tag
    return json.dumps(data)


def keys(caption):
    image = Image.new("L", (640, 480), 238)
    draw = ImageDraw.Draw(image)
    for row in range(3):
        for col in range(10 - row):
            x, y = 4 + col * 63 + row * 29, 213 + row * 78
            draw.rounded_rectangle((x, y, x + 54, y + 63), 5, fill=42)
            draw.text((x + 24, y + 21), caption, fill=220)
    return image


def page(n):
    im = Image.new("L", (640, 480), 10 + 33 * n)
    ImageDraw.Draw(im).rectangle((0, 190, 205, 275), fill=249)
    draw = ImageDraw.Draw(im)
    for i in range(0, 480, 30):
        draw.line((0, i, 639, i), fill=145)
    return im


class Policy(unittest.TestCase):
    def test_flush_buttons_have_live_tags(self):
        for width in (92, 126, 148):
            im = Image.new("L", (640, 480), 31)
            draw = ImageDraw.Draw(im)
            for left in (0, 640 - width):
                draw.rectangle((left, 410, left + width - 1, 479), fill=83)
                draw.rectangle((left + 15, 438, left + 55, 445), fill=255)
            boxes = op.controls(im)
            view, tags = op.annotate(im, boxes)
            self.assertEqual(len(tags), 2)
            self.assertLessEqual(abs(tags["A"][0] - width // 2), 3)
            self.assertLessEqual(abs(tags["B"][0] - (640 - width // 2)), 3)
            self.assertFalse(op.controls(Image.new("L", (640, 480), 31)))

    def test_operator_scope_and_no_privileged_calls(self):
        for app in ("launcher", "settings", "minicpm_go", "custom_ungranted", "photos"):
            with self.assertRaises(ValueError):
                op.validate_goal(app, GOAL)
        with patch.object(op.gestures, "operator_target", return_value=True):
            self.assertTrue(op.validate_goal("custom", GOAL))
            self.assertEqual(op.parse(action([105, 124]), "custom")["points"], [105, 124])

    def test_local_preflight_and_limits(self):
        for goal in (
            "",
            None,
            " " * 6,
            "A" * 97,
            "下一页\n另一页",
            "打开系统设置",
            "支付订单",
            "允许权限申请",
            "拍照",
            "关机",
            "输入密码",
            "登录账户",
            "PIN 键盘",
            "验证码",
            "开启跑分",
            "请校准",
            "安装插件",
            "send email",
            "cReDenTiAL",
            "PＡs s wＯr d",
            "locate 123456",
        ):
            with self.subTest(goal=goal), self.assertRaises(ValueError):
                op.validate_goal("imu_ahrs", goal)
        for limit in (-1, False, True, 0, 4, 8, 1.0):
            with self.assertRaises(ValueError):
                op.validate_goal("imu_ahrs", GOAL, limit)

    def test_model_stops_and_sensitive_fields(self):
        for fields in (
            dict(scene="secret"),
            dict(scene="unknown"),
            dict(label="允许"),
            dict(expect="登录后"),
            dict(label="Confirm"),
            dict(label="submit"),
            dict(label="开始"),
            dict(evidence="请输入密码"),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                op.parse(action([104, 87], **fields), "imu_ahrs")
        for text in (
            STOP,
            DONE.replace("标题为第二页", "完成"),
            DONE.replace("标题为第二页", "显示验证码"),
        ):
            with self.assertRaises(ValueError):
                op.parse(text, "imu_ahrs")

    def test_single_action_schema_no_loose_types_or_extra_fields(self):
        invalid = (
            None,
            "null",
            "[]",
            DONE + DONE,
            "x" * 801,
            DONE.replace("{", '{"action":"done",'),
            action([50, 60], command="ls"),
            action([50, 60], action="exec"),
            action([50, 60], action="swipe"),
            action([60.5, 76]),
            action([True, 87]),
            action([68, "50"]),
            action([5, 209]),
            action([106, 331, 115, 334]),
            action([639, 478]),
            action([155, 420, 575, 420]),
        )
        for text in invalid:
            with self.subTest(answer=text), self.assertRaises(ValueError):
                op.parse(text, "imu_ahrs")
        with self.assertRaises(ValueError):
            op.parse(action([551, 455]), "imu_ahrs")
        self.assertEqual(op.parse(action([420, 203, 100, 205]), "imu_ahrs")["action"], "swipe")

    def test_prompt_for_independent_verifier(self):
        verify = op.prompt_for(GOAL, dict(phase="verify", left=0), [])
        self.assertIn("独立只读验收", verify)
        self.assertNotIn('"points"', verify)
        plan = op.prompt_for(
            GOAL, dict(phase="plan", left=2), [dict(points=[99, 100], expect="第一页")]
        )
        self.assertIn("第一页", plan)
        self.assertIn('"points"', plan)
        self.assertIn('"swipe"', plan)


class Operator(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.reports = []
        self.wait = Mock()
        self.guard = Mock()
        self.trace = []
        for name in (
            "socket.socket.connect",
            "socket.getaddrinfo",
            "subprocess.Popen",
            "observe.infer",
        ):
            p = patch(name, side_effect=AssertionError("external operations disabled"))
            p.start()
            self.addCleanup(p.stop)

    def drive(self, answers, capture=None, **kw):
        seq = iter(answers)

        def ask(im, goal, config, context, check):
            self.assertEqual(config["mode"], "goal-v1")
            self.trace.append((dict(config), list(context)))
            check()
            return next(seq)

        return op.run(
            capture or (lambda: page(len(self.out))),
            self.wait,
            self.out.append,
            lambda message, n: self.reports.append((message, n)),
            GOAL,
            "imu_ahrs",
            self.guard,
            ask=ask,
            **kw,
        )

    def test_benchmark_only_exposes_verified_mode_switch(self):
        from test_observe import menu

        answer = json.loads(tagged("A"))
        answer["label"] = "切换模式"
        replies = iter([json.dumps(answer), DONE, DONE])

        def ask(im, goal, options, history, guard):
            self.assertEqual(options["tags"], ["A"] if not self.out else [])
            return next(replies)

        receipt = op.run(
            lambda: menu(len(self.out), len(self.out)),
            self.wait,
            self.out.append,
            lambda *args: None,
            "切换下一模式",
            "benchmark",
            self.guard,
            ask=ask,
        )
        self.assertEqual(receipt["steps"], 1)
        self.assertEqual(self.out, [[120, 430]])
        for row in ([480, 420], [500, 350], [540, 45], [24, 24], [478, 230, 149, 230]):
            with self.assertRaises(ValueError):
                op.parse(action(row), "benchmark")

    def test_benchmark_never_uploads_unknown_frame_or_selects_wrong_tag(self):
        from test_observe import menu

        ask = Mock(return_value=tagged("B"))
        with self.assertRaises(ValueError):
            op.run(
                lambda: page(0),
                self.wait,
                self.out.append,
                Mock(),
                GOAL,
                "benchmark",
                self.guard,
                ask=ask,
            )
        ask.assert_not_called()
        with self.assertRaises(ValueError):
            op.run(
                lambda: menu(),
                self.wait,
                self.out.append,
                Mock(),
                GOAL,
                "benchmark",
                self.guard,
                ask=ask,
            )
        self.assertFalse(self.out)

    def test_swipe_tap_then_independent_confirmation(self):
        swipe = [472, 257, 153, 257]
        tap = [135, 243]
        receipt = self.drive([action(swipe), action(tap), DONE, DONE])
        self.assertEqual(receipt, dict(steps=2, calls=4, evidence="标题为第二页"))
        self.assertEqual(self.out, [swipe, tap])
        self.assertEqual(self.trace[1][1], [{"points": swipe, "expect": "出现第二页"}])
        self.assertEqual(
            self.trace[-1], ({"mode": "goal-v1", "phase": "verify", "left": 0, "tags": []}, [])
        )
        self.assertTrue(self.reports[-1][0].startswith("模型复核达成"))

    def test_goal_already_reached_does_not_dispatch(self):
        receipt = self.drive([DONE, DONE])
        self.assertEqual((receipt["steps"], receipt["calls"]), (0, 2))
        self.assertFalse(self.out)

    def test_cannot_dispatch_from_verifier(self):
        with self.assertRaisesRegex(ValueError, "确认目标"):
            self.drive([DONE, action([120, 88])])
        self.assertFalse(self.out)

    def test_reject_near_repeat_and_unchanged_page(self):
        first = action([100, 113])
        with self.assertRaisesRegex(ValueError, "相邻动作"):
            self.drive([first, action([119, 111])])
        self.assertEqual(len(self.out), 1)
        self.out.clear()
        with self.assertRaisesRegex(ValueError, "未变"):
            self.drive([first], capture=lambda: page(0))
        self.assertEqual(len(self.out), 1)

    def test_cycle_does_not_trigger_another_write(self):
        with self.assertRaisesRegex(ValueError, "已访问"):
            self.drive(
                [action([110, 124]), action([218, 113])], capture=lambda: page(len(self.out) % 2)
            )
        self.assertEqual((len(self.out), len(self.trace)), (2, 2))

    def test_budget_failure_not_completion(self):
        with self.assertRaisesRegex(ValueError, "预算"):
            self.drive([action([103, 129]), action([211, 131])], limit=1)
        self.assertEqual((len(self.out), len(self.trace)), (1, 2))

    def test_manual_takeover_and_expired_authorization(self):
        def cancelled():
            if self.trace:
                raise ValueError("用户已接管")

        self.guard.side_effect = cancelled
        with self.assertRaisesRegex(ValueError, "接管"):
            self.drive([action([103, 115])])
        self.guard.side_effect = None
        with patch.object(op.time, "monotonic", side_effect=[0, 105]):
            with self.assertRaisesRegex(ValueError, "超时"):
                self.drive([])
        with patch.object(op.gestures, "operator_target", side_effect=[True, False]):
            with self.assertRaisesRegex(ValueError, "授权"):
                self.drive([])
        self.assertFalse(self.out)

    def test_recheck_changed_region_after_inference(self):
        im = page(0)
        stale = im.copy()
        stale.paste(10, (125, 222, 141, 238))
        with self.assertRaisesRegex(ValueError, "推理期间画面变化"):
            self.drive([action([132, 230])], capture=Mock(side_effect=[im, im, stale]))
        self.assertFalse(self.out)

    def test_unstable_or_malformed_frames_never_queried(self):
        for frames in (
            [page(0), page(1)],
            [page(0).convert("RGB")],
            [Image.new("L", (640, 480), 26)],
            [Image.new("L", (480, 640), 126)],
        ):
            with self.assertRaises(ValueError):
                self.drive([], capture=Mock(side_effect=frames))
        self.assertFalse(self.trace)
        self.assertFalse(self.out)

    def test_keyboard_stops_before_upload_without_blocking_ordinary_buttons(self):
        for letter in ("z", "A"):
            with self.assertRaisesRegex(ValueError, "键盘"):
                self.drive([], capture=lambda: keys(letter))
        self.assertFalse(self.trace)
        self.assertFalse(self.out)
        for labels in (("NEXT", "INFO"), ("next", "info")):
            image = demo.sample(1)
            d = ImageDraw.Draw(image)
            for box, caption in zip(demo.RECT, labels):
                d.rectangle(box, fill=35)
                d.text((box[0] + 35, box[1] + 50), caption, fill=255)
            boxes = op.controls(image)
            self.assertEqual(len(boxes), 2)
            self.assertFalse(op.keyboard(boxes))

    def test_local_tags_refuse_stale_or_fabricated_coordinates(self):
        tags = {"A": [210, 104], "B": [554, 442]}
        for text in (action([217, 90]), tagged("X"), tagged("B")):
            with self.assertRaises(ValueError):
                op.parse(text, "imu_ahrs", tags)
        self.assertEqual(op.parse(tagged("A"), "imu_ahrs", tags)["points"], [210, 104])

    def test_unboxed_tap_grid_and_visual_evidence(self):
        for invalid in ("A6", None, "B1"):
            with self.assertRaises(ValueError):
                op.parse(action([121, 210], cell=invalid), "imu_ahrs")
        self.assertEqual(op.parse(action([121, 210], cell="B3"), "imu_ahrs")["points"], [121, 210])
        blank = Image.new("L", (640, 480), 15)
        blank.putpixel((129, 12), 240)
        with self.assertRaisesRegex(ValueError, "控件"):
            self.drive([action([121, 210])], capture=lambda: blank)
        self.assertFalse(self.out)

    def test_takeover_immediately_after_send_prevents_next_frame(self):
        def stop():
            if self.out:
                raise ValueError("已接管")

        self.guard.side_effect = stop
        with self.assertRaisesRegex(ValueError, "接管"):
            self.drive([action([143, 217]), DONE, DONE])
        self.assertEqual(len(self.out), 1)
        self.assertEqual(len(self.trace), 1)

    def test_both_generated_targets(self):
        for right in (False, True):
            replies = [tagged("B" if right else "A"), DONE, DONE]
            with patch.object(op.observe, "infer", side_effect=replies), patch("builtins.print"):
                row = demo.exercise(op, right)
            self.assertTrue(demo.hit(row, right))
            self.assertFalse(demo.hit(row, not right))


if __name__ == "__main__":
    unittest.main()
