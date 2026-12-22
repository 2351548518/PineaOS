"""Synthetic, isolated local plans. No physical camera, audio, UI events or network."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import harness as h
from sequence import parse_sequence, validate_sequence, describe_sequence, verify_plan
from panel import Panel
from chat_ui import syllables

PHOTO = "打开相机 拍一张照片之后打开相册 查看照片"
LIGHT = "打开设置调节显示亮度到七十之后碰一下桌面的宠物"
P = ["camera", "snap", "photos", "view"]
L = ["settings", "brightness:70", "home", "pet"]


class Grammar(unittest.TestCase):
    def test_complete_camera_commands(self):
        for text in (
            PHOTO,
            "打开相机然后拍一张照片再打开相册查看照片",
            "请你先打开照相机，帮我拍一张照，然后到相册里查看刚拍的那张照片。",
            "用相机拍照然后给我看看刚拍的照片",
            "拍摄一张照片，拍完后打开图库",
            "请拍照后查看这张照片",
            "打开相机拍照后进入相册查看刚刚拍摄的照片",
        ):
            self.assertEqual(parse_sequence(text), P, text)

    def test_display_and_pet(self):
        for text in (
            "打开设置调节显示亮度之后碰一下桌面的宠物",
            "设置亮度后回桌面",
            "先摸宠物再打开设置调节亮度",
        ):
            self.assertIsNone(parse_sequence(text))
        for text in (
            LIGHT,
            "打开设置调节显示亮度到七十然后碰一下桌面的宠物",
            "打开系统设置，把屏幕亮度调整至７０％，随后回到桌面摸摸小宠物",
            "调整亮度，调到百分之七十，摸一下桌宠",
            "请将显示屏亮度调成百分之七十并返回主界面，点击宠物",
        ):
            self.assertEqual(parse_sequence(text), L, text)
        self.assertIn("70%", describe_sequence(L))

    def test_bounded_screen_reads(self):
        for text, steps in (
            ("打开设置查看当前亮度然后返回桌面", ["settings", "read", "home"]),
            ("打开相机读取预览状态再回桌面", ["camera", "read", "home"]),
            ("查看桌面状态", ["home", "read"]),
            ("返回桌面查看当前页面状态", ["home", "read"]),
            ("帮我看看现在的屏幕亮度", ["settings", "read"]),
            ("打开相机预览，然后查看当前相机预览状态", ["camera", "read"]),
        ):
            self.assertEqual(parse_sequence(text), steps, text)
            self.assertIn("读取", describe_sequence(steps))
        expected = ["settings", "read", "home"]
        self.assertEqual(verify_plan(expected, "open settings,read screen,go home"), expected)
        with self.assertRaises(ValueError):
            verify_plan(expected, "settings,brightness:70,home")
        self.assertEqual(parse_sequence(PHOTO), P)

    def test_reads_are_not_photo_views_or_access_to_unrelated_screens(self):
        for text in (
            "打开相机查看当前亮度",
            "打开设置读取预览状态",
            "读取预览状态",
            "不要查看桌面状态",
            "查看桌面状态再上传",
            "打开相册读取状态",
            "打开相机拍照读取状态",
            "打开设置读取状态吗",
            "打开设置查看照片",
        ):
            self.assertIsNone(parse_sequence(text), text)
        for steps in (
            ["read", "home"],
            ["camera", "snap", "read"],
            ["home", "pet", "read"],
            ["settings", "brightness:70", "read"],
            P + ["read"],
            ["home", "read", "read"],
        ):
            with self.assertRaises(ValueError):
                validate_sequence(steps)

    def test_brightness_bounds_and_variants(self):
        for number in range(10, 101):
            self.assertEqual(
                parse_sequence("调节亮度到%d%%" % number), ["settings", f"brightness:{number}"]
            )
        for word, n in (
            ("十", 10),
            ("十一", 11),
            ("二十五", 25),
            ("六十", 60),
            ("九十九", 99),
            ("一百", 100),
        ):
            self.assertEqual(
                parse_sequence("把屏幕亮度调到百分之" + word), ["settings", f"brightness:{n}"]
            )

    def test_composable_actions(self):
        for text, steps in [
            ("设置亮度到70后回桌面", ["settings", "brightness:70", "home"]),
            ("打开相机预览后返回桌面摸宠物", ["camera", "home", "pet"]),
            ("先摸宠物再打开设置调节亮度至70%", ["home", "pet", "settings", "brightness:70"]),
            (
                "先进入设置调节亮度到60%，再打开相机预览一下然后回到桌面",
                ["settings", "brightness:60", "camera", "home"],
            ),
            (PHOTO + "，然后" + LIGHT, P + L),
            ("打开相机拍照后打开相册再返回桌面", P + ["home"]),
            ("先摸一下宠物再进入相机拍一张", ["home", "pet", "camera", "snap"]),
        ]:
            self.assertEqual(parse_sequence(text), steps, text)

    def test_unrecognized_or_unsafe_suffix_cancels_the_entire_plan(self):
        for text in (
            "打开相机",
            "打开设置",
            "打开相册",
            "亮度",
            "返回桌面",
            "打开相机后不要拍照",
            "如何打开相机拍照",
            "如果我说" + PHOTO,
            "举例：" + PHOTO,
            "文件说请" + PHOTO,
            "不要" + PHOTO,
            "请解释" + PHOTO,
            PHOTO + "吗？",
            "假装" + PHOTO,
            PHOTO + "再删除刚才的照片",
            PHOTO + "并上传给朋友",
            PHOTO + "再看上一张",
            "打开相机以后打开相册查看照片",
            "打开相机拍照然后打开相册看昨天的照片",
            "打开相机然后拍两张照片",
            "相册查看照片",
            "拍一张再拍一张",
            "拍照然后",
            "在拍照",
            "正在拍照",
            "调亮度到",
            "把亮度调到9%",
            "亮度调到101%",
            "亮度调到百分之五",
            "打开相机部分语音没听懂拍照",
            "打开相机\n拍摄一张照片",
            "打开相册查看照片再打开相机拍照",
            PHOTO * 2,
            "采集" + "打开相机" * 100,
        ):
            self.assertIsNone(parse_sequence(text), text)

    def test_invalid_atomic_plans(self):
        for steps in (
            (),
            None,
            [],
            ["camera"],
            ["photo", "view"],
            ["snap", "camera"],
            ["photos", "view"],
            ["camera", "snap", "photos"],
            ["camera", "snap", "view"],
            P + P,
            P + ["photos", "view"],
            ["settings", "brightness:05"],
            ["settings", "brightness:200"],
            ["settings", "brightness:90.0"],
            ["settings", "snap"],
            ["home", "brightness:60"],
            ["settings", "pet"],
            ["home", "home"],
            L + ["pc"],
            P + L + ["home"],
            ["home", {}],
            ["camera", "file:///tmp/a.jpg"],
            ["camera", "snap", "photos", "other.jpg"],
        ):
            with self.assertRaises(ValueError, msg=repr(steps)):
                validate_sequence(steps)
        self.assertIsNot(validate_sequence(P), P)

    def test_on_device_keyboard_has_required_candidates(self):
        chars = syllables()
        for text, words in [
            (
                PHOTO.replace(" ", ""),
                "da kai xiang ji pai yi zhang zhao pian zhi hou da kai xiang ce cha kan zhao pian",
            ),
            (
                LIGHT,
                "da kai she zhi tiao jie xian shi liang du dao qi shi zhi hou peng yi xia zhuo mian de chong wu",
            ),
            (
                "你测试一下和等更多长程复杂的任务",
                "ni ce shi yi xia he deng geng duo chang cheng fu za de ren wu",
            ),
        ]:
            self.assertEqual(len(text), len(words.split()))
            for c, word in zip(text, words.split()):
                self.assertIn(c, chars[word], word)


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for swap in (patch.object(h, "DATA", Path(temp.name)), patch.object(h, "call", self.call)):
            swap.start()
            self.addCleanup(swap.stop)
        self.sid = "42"
        self.installed = {"camera", "photos", "settings"}
        self.actions = []
        self.panel = Panel(self.call)
        self.panel.sid = self.sid

    def call(self, route, **body):
        if body.get("_sid") != self.sid:
            raise ValueError("stale")
        if route == "apps" and body["op"] == "list":
            return dict(apps=[dict(id=app, name=app) for app in self.installed])
        if route == "record":
            self.actions.append(body)
            return {}
        raise AssertionError("Unexpected delegate " + route)

    def send(self, text):
        self.panel.handle("compose")
        self.panel.input_text = text
        return self.panel.handle("send")

    def test_text_no_cloud_or_click_and_consume_once(self):
        self.assertEqual(self.send(PHOTO), "run-sequence")
        self.assertEqual(self.panel.take_sequence(), P)
        with self.assertRaises(ValueError):
            self.panel.take_sequence()
        self.assertEqual(self.send(LIGHT), "run-sequence")
        self.assertEqual(self.panel.take_sequence(), L)
        self.assertEqual([a["role"] for a in self.actions], ["user", "tool", "user", "tool"])

    def test_manual_whole_plan_confirm_and_cancel(self):
        h.set_execution_mode(self.sid, "ask")
        self.assertIsNone(self.send(PHOTO))
        self.assertEqual(self.panel.page, "详情")
        self.assertEqual(self.panel.item["sequence"], P)
        self.assertIn("本次", self.panel.item["body"])
        self.panel.handle("back")
        with self.assertRaises(ValueError):
            self.panel.take_sequence()
        with self.assertRaises(ValueError):
            self.panel.handle("confirm-sequence")
        self.assertIsNone(self.send(LIGHT))
        self.assertEqual(self.panel.handle(self.panel.item["action"]), "run-sequence")
        self.assertEqual(self.panel.take_sequence(), L)

    def test_modes_and_expiry(self):
        self.send(PHOTO)
        h.set_execution_mode(self.sid, "ask")
        with self.assertRaises(ValueError):
            self.panel.take_sequence()
        self.send(PHOTO)
        self.panel.item["stamp"] -= 121
        with self.assertRaises(ValueError):
            self.panel.handle("confirm-sequence")
        self.panel.start_sequence(L)
        self.panel.item["sequence"][:] = P
        with self.assertRaises(ValueError):
            self.panel.handle("confirm-sequence")
        h.set_execution_mode(self.sid, "full")
        self.send(PHOTO)
        with patch.object(time, "monotonic", return_value=time.monotonic() + 9):
            with self.assertRaises(ValueError):
                self.panel.take_sequence()

    def test_missing_dependencies_and_stale_or_mutated_handoffs(self):
        self.installed.remove("photos")
        with self.assertRaises(ValueError):
            self.send(PHOTO)
        self.assertIsNone(self.panel.pending_sequence)
        self.installed.add("photos")
        self.panel.start_sequence(L)
        self.panel.pending_sequence[:] = P
        with self.assertRaises(ValueError):
            self.panel.take_sequence()
        self.panel.start_sequence(P)
        self.sid = "43"
        with self.assertRaises(ValueError):
            self.panel.take_sequence()

    def test_voice_function_and_fallback(self):
        for name, params in (
            ("go_sequence", {}),
            ("go_heard", {}),
            ("go_apps", {"op": "list"}),
            ("go_apps", {"op": "open", "app": "camera"}),
        ):
            agent = h.Harness(self.sid, foreground=True)
            payload = dict(params, utterance=PHOTO)
            result = agent.invoke("one", name, payload)
            self.assertEqual(result.get("sequence"), P, result)
            self.assertEqual(result["state"], "ready")
            self.assertNotIn("sequence", agent.invoke("one", name, payload))
            self.assertNotIn("sequence", agent.invoke("two", name, payload))
        self.assertFalse(any(x["role"] == "assistant" for x in self.actions))

    def test_voice_model_proposal_must_match_and_cannot_mutate_handoff(self):
        self.assertEqual(h.SCHEMA["go_sequence"]["parameters"]["required"], ["utterance"])
        for text, actions in ((PHOTO, P), (LIGHT, L), (PHOTO + "之后" + LIGHT, P + L)):
            for plan in (
                actions[:],
                json.dumps(actions, separators=(",", ":")),
                ", ".join(actions),
            ):
                agent = h.Harness(self.sid, foreground=True)
                reply = agent.invoke("fc", "go_sequence", dict(utterance=text, plan=plan))
                if isinstance(plan, list):
                    plan.clear()
                self.assertEqual(reply.get("sequence"), actions, reply)
                self.assertEqual(reply["state"], "ready")
                self.assertNotIn(
                    "sequence", agent.invoke("other", "go_heard", dict(utterance=text))
                )

    def test_proposal_never_authorizes_an_extra_step_or_a_partial_action(self):
        for text, plan in (
            (PHOTO, "camera,snap"),
            (PHOTO, ",".join(P + ["home"])),
            (PHOTO, L),
            (LIGHT, "settings,brightness:60,home,pet"),
            (LIGHT, "home,pet,settings,brightness:70"),
            ("打开相机预览后回到桌面", "camera,snap,home"),
            ("打开相机预览", P),
            (PHOTO + "再上传", P),
            ("不要" + PHOTO, P),
            ("", P),
            ("照原计划办", P),
        ):
            agent = h.Harness(self.sid, foreground=True)
            reply = agent.invoke("fc", "go_sequence", dict(utterance=text, plan=plan))
            self.assertIn("error", reply, (text, plan, reply))
            self.assertNotIn("sequence", reply)
        self.assertFalse(any(x["role"] == "tool" for x in self.actions))

    def test_plan_invalid_payloads(self):
        for plan in (
            None,
            True,
            {},
            [],
            [True, "home"],
            ["camera", ["snap"]],
            "",
            "[",
            "]",
            json.dumps(P + ["unknown"]),
            ",".join(P) + ",",
            "camera;snap;photos;view",
            "camera,snap,photos,view\0",
            "camera,snap,photos,view" + " " * 256,
            "camera,snap,photos,view,exec:foo",
            "camera,snap,photos,view,/tmp/file.jpg",
        ):
            agent = h.Harness(self.sid, foreground=True)
            reply = agent.invoke("fc", "go_sequence", dict(utterance=PHOTO, plan=plan))
            self.assertIn("error", reply, (plan, reply))
        agent = h.Harness(self.sid, foreground=True)
        self.assertIn("error", agent.invoke("none", "go_sequence", dict(plan=P)))
        self.assertFalse(any(x["role"] == "tool" for x in self.actions))

    def test_rejected_proposal_cannot_retry_by_rewording_same_turn(self):
        agent = h.Harness(self.sid, foreground=True)
        self.assertIn(
            "error",
            agent.invoke(
                "a",
                "go_sequence",
                dict(utterance=PHOTO, plan=P),
                user_text="打开相机预览后回到桌面",
            ),
        )
        for name, params in (
            ("go_sequence", dict(utterance=PHOTO)),
            ("go_heard", dict(utterance=PHOTO)),
            ("go_apps", dict(utterance="打开相机", op="open", app="camera")),
        ):
            self.assertIn("error", agent.invoke(name, name, params))
        agent.end_turn("未执行")
        self.assertEqual(
            agent.invoke("b", "go_sequence", dict(utterance=PHOTO, plan=P))["sequence"], P
        )

    def test_voice_manual_handshake(self):
        import live
        from fixtures.legacy_ui import main

        h.set_execution_mode(self.sid, "ask")
        result = h.Harness(self.sid, foreground=True).invoke(
            "f", "go_sequence", dict(utterance=LIGHT, plan=",".join(L))
        )
        self.assertEqual(result["state"], "review")
        fixture = live.Live()
        fixture._handoff = (self.sid, None, None, time.monotonic(), result["sequence"], "ask")
        with patch.object(main, "call", return_value={"session": {"id": self.sid}}):
            self.assertIsNone(main.receive_handoff(self.panel, fixture))
        self.assertEqual(self.panel.page, "详情")
        self.assertEqual(self.panel.item["sequence"], L)
        self.assertIsNone(self.panel.pending_sequence)

    def test_voice_refuses_background_and_invented_steps(self):
        for agent, payload, user_text in (
            (h.Harness(self.sid), dict(utterance=PHOTO), None),
            (h.Harness(self.sid, 3), dict(utterance=PHOTO), None),
            (h.Harness(self.sid, foreground=True), dict(utterance=PHOTO, steps=P), None),
            (h.Harness(self.sid, foreground=True), dict(utterance=PHOTO), "不要拍照"),
            (h.Harness(self.sid, foreground=True), dict(utterance=PHOTO + "发给别人"), None),
        ):
            result = agent.invoke("call", "go_sequence", payload, user_text=user_text)
            self.assertIn("error", result)
            self.assertNotIn("sequence", result)


if __name__ == "__main__":
    unittest.main()
