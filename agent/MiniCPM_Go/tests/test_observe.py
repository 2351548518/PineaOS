"""Screen verification against synthetic luminance frames only. No device or network."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import observe as o


def selector(title=0, active=0, counter=0):
    im = Image.new("RGB", (640, 480), (16, 44, 55))
    d = ImageDraw.Draw(im)
    dark = "#2a5263"
    mint = "#aef4db"
    card = "#204557"
    d.ellipse((17, 18, 75, 76), fill=card)
    d.line([(51, 37), (41, 47), (51, 57)], fill="white", width=3)
    d.rounded_rectangle((448, 19, 621, 75), 22, fill=dark)
    d.rectangle((504, 42, 557, 49), fill="white")
    for i in range(5):
        x = 20 + i * 122
        d.rounded_rectangle((x, 98, x + 111, 152), 22, fill=mint if i == active else dark)
        d.rectangle((x + 40, 120, x + 60, 131), fill=dark if i == active else "white")
    d.rounded_rectangle((20, 173, 619, 377), 22, fill=card)
    d.rectangle((48, 205, 133 + title * 18, 223), fill="white")
    d.rounded_rectangle((20, 400, 219, 459), 22, fill=dark)
    d.rectangle((86, 423, 156, 438), fill="white")
    d.rounded_rectangle((420, 400, 619, 459), 22, fill=mint)
    d.rectangle((485, 423, 556, 438), fill="#12343b")
    d.rectangle((299, 424, 307 + counter * 6, 438), fill="#b6d1db")
    return im


def menu(title=0, mark=0):
    return selector(title, mark, mark).convert("L")


def screen(value):
    return Image.new("L", (640, 480), value)


def command(option, proof="看到菜单"):
    return json.dumps({"select": option, "evidence": proof}, ensure_ascii=False)


class Menu(unittest.TestCase):
    def test_signature_zones_are_independent(self):
        first = o.signature(menu())
        self.assertEqual(len(first), 3)
        self.assertEqual(first, o.signature(menu()))
        second = o.signature(menu(title=1))
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])
        third = o.signature(menu(mark=1))
        self.assertEqual(first[0], third[0])
        self.assertNotEqual(first[1], third[1])
        outside = menu()
        outside.putpixel((130, 120), 221)
        self.assertEqual(first, o.signature(outside))

    def test_signature_rejects_unrecognized_screens(self):
        for im in (screen(0), menu().resize((480, 640)), screen(255)):
            self.assertIsNone(o.signature(im))
        for box in [
            (51, 414, 52, 415),
            (455, 414, 456, 415),
            (326, 85, 327, 86),
            (326, 383, 327, 384),
            (30, 28, 57, 64),
            (0, 192, 320, 235),
            (280, 408, 360, 450),
            (20, 98, 132, 153),
            (263, 98, 376, 153),
            (448, 19, 622, 76),
        ]:
            with self.subTest(box=box):
                im = menu()
                im.paste(0, box)
                self.assertIsNone(o.signature(im))

    def test_local_waits_until_two_consecutive_new_frames(self):
        old, new = menu(), menu(1, 1)
        capture = Mock(side_effect=[old, old, old, new, old, new, new, new])
        events = []
        o.local(
            capture,
            Mock(),
            lambda n: events.append(("send", n, capture.call_count)),
            lambda label, n: events.append(("report", n, capture.call_count)),
        )
        self.assertEqual(
            events, [("report", 0, 2), ("send", 0, 2), ("report", 1, 7), ("send", 1, 8)]
        )

    def test_no_blind_taps_or_returns(self):
        for im in (
            menu(),
            menu(1, 0),
            menu(0, 1),
            menu(2, 2),
            selector(1, 1, 0).convert("L"),
            screen(2),
        ):
            sent = []
            with self.assertRaises(ValueError):
                o.local(Mock(side_effect=[menu(), menu()] + [im] * 12), Mock(), sent.append, Mock())
            self.assertEqual(sent, [0])
        sent = []
        with self.assertRaises(ValueError):
            o.local(Mock(return_value=screen(255)), Mock(), sent.append, Mock())
        self.assertEqual(sent, [])

    def test_last_moment_change_abandons_return(self):
        sent = []
        frames = [menu(), menu(), menu(1, 1), menu(1, 1), menu(2, 2)]
        with self.assertRaisesRegex(ValueError, "返回前"):
            o.local(Mock(side_effect=frames), Mock(), sent.append, Mock())
        self.assertEqual(sent, [0])


class Decisions(unittest.TestCase):
    def test_parse_stop_done_candidate_and_fences(self):
        for option in (-1, 0, 2):
            payload = command(option, "  标题\n 和   图标 ")
            for answer in (
                payload,
                " \n" + payload,
                "" + chr(96) * 3 + "json\n" + payload + "\n" + chr(96) * 3,
            ):
                self.assertEqual(o.decision(answer, {2: [65, 60]}), (option, "标题 和 图标"))

    def test_reject_unsupported_action_or_bad_evidence(self):
        for invalid in [
            None,
            "空",
            "{}",
            "[]",
            command(1),
            command(3),
            command(-2),
            command(True),
            command(False),
            command(2.0),
            command("2"),
            command(2, " 无 "),
            command(2, "a" * 101),
            command(2, ["OK"]),
            '{"select":2}',
            command(2) + "后续",
            '{"select":2,"evidence":"菜单","x":1}',
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                o.decision(invalid, {2: [65, 60]})


class Visual(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.queries = []
        self.notes = []
        self.wait = Mock()
        self.check = Mock()
        self.actions = [[105, 202], [503, 321, 266, 300]]
        # Any unexpected path into the real transport should fail locally.
        for target in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            guarded = patch(target, side_effect=AssertionError("external operation"))
            guarded.start()
            self.addCleanup(guarded.stop)

    def apply(self, frames, answers, actions=None, goal="切换页面"):
        replies = iter(answers)

        def offline(im, question, remaining, used, check):
            self.assertEqual(question, goal)
            self.queries.append((tuple(remaining), tuple(used)))
            return next(replies)

        o.visual(
            Mock(side_effect=frames),
            self.wait,
            self.sent.append,
            lambda s, n: self.notes.append((s, n)),
            goal,
            self.actions if actions is None else actions,
            self.check,
            ask=offline,
        )

    def test_select_by_original_number_then_check_goal(self):
        self.apply(
            [screen(i) for i in (11, 12, 28, 28, 62, 62)],
            [command(2), command(1), command(0, "已显示目标页面")],
        )
        self.assertEqual(self.queries, [((1, 2), ()), ((1,), (2,)), ((), (2, 1))])
        self.assertEqual(self.sent, [1, 0])
        self.assertIn("已显示目标页面", self.notes[-1][0])
        self.assertEqual(self.notes[-1][1], 2)
        self.assertEqual(self.check.call_count, 6)

    def test_goal_already_met(self):
        self.apply([screen(20), screen(21)], [command(0)])
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.queries), 1)

    def test_model_refuses_or_selects_used_number(self):
        with self.assertRaisesRegex(ValueError, "权限"):
            self.apply([screen(21)], [command(-1, "权限提示")])
        self.assertEqual(self.sent, [])
        with self.assertRaises(ValueError):
            self.apply([screen(21), screen(21), screen(80)], [command(1), command(1)])
        self.assertEqual(self.sent, [0])

    def test_duplicate_coordinates_do_not_repeat_action(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            self.apply(
                [screen(i) for i in (20, 20, 71, 71)],
                [command(1), command(2)],
                [[10, 80], [10, 80]],
            )
        self.assertEqual(self.sent, [0])

    def test_wait_for_delayed_screen_change_then_reassess(self):
        self.apply([screen(i) for i in (9, 9, 9, 60, 60)], [command(1), command(0)])
        self.assertEqual(self.sent, [0])
        self.wait.assert_any_call(0.48)
        self.assertEqual(len(self.queries), 2)

    def test_no_visible_change_aborts_without_resending(self):
        with self.assertRaisesRegex(ValueError, "变化"):
            self.apply([screen(9)] * 4, [command(1)])
        self.assertEqual(self.sent, [0])
        self.assertEqual(len(self.queries), 1)

    def test_screen_changes_while_model_runs(self):
        for selection in (0, 1):
            with self.assertRaisesRegex(ValueError, "画面已变"):
                self.apply([screen(0), screen(75)], [command(selection)])
        self.assertEqual(self.sent, [])

    def test_tiny_change_at_either_endpoint_cancels_swipe(self):
        im = screen(10)
        self.assertFalse(o.similar(im, im.resize((480, 640))))
        for x, y in ((503, 321), (266, 300)):
            changed = im.copy()
            changed.paste(245, (x - 10, y - 10, x + 10, y + 10))
            self.assertTrue(o.similar(im, changed))
            self.assertFalse(o.similar(im, changed, self.actions[1]))
            with self.assertRaises(ValueError):
                self.apply([im, changed], [command(2)])
        self.assertEqual(self.sent, [])

    def test_manual_takeover_after_decision(self):
        self.check.side_effect = [None, ValueError("手动接管")]
        with self.assertRaisesRegex(ValueError, "手动接管"):
            self.apply([screen(12)], [command(1)])
        self.assertEqual(self.sent, [])

    def test_empty_invalid_or_oversize_job(self):
        for goal, actions in [
            (" ", self.actions),
            ("超" * 97, self.actions),
            ("目标", []),
            ("目标", [[1, 2]] * 5),
        ]:
            with self.assertRaises(ValueError):
                self.apply([], [], actions, goal)
        self.assertEqual(self.queries, [])
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
