"""Local contract tests for the pet reply worker. No device, network or keys."""

import base64
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import ambient_reply as brain
from ambient_persona import persona, context

MEMORY = dict(mood=2, bond=3, period=4, favorite=3)
LINE = "下班一起挥挥爪吧喵！"


def result(text, **extra):
    return {
        "choices": [
            {"message": dict(role="assistant", content=text, **extra), "finish_reason": "stop"}
        ]
    }


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def frame(size=(192, 144), fmt="JPEG"):
    data = BytesIO()
    Image.new("RGB", size, "#233a7a").save(data, fmt, exif=b"Exif\x00\x00private-stub")
    return encoded(data.getvalue())


class AmbientBrain(unittest.TestCase):
    def setUp(self):
        http = patch.object(brain.http.client, "HTTPSConnection")
        key = patch.object(brain, "read_key", return_value="fake-only-no-map")
        self.addCleanup(http.stop)
        self.addCleanup(key.stop)
        self.conn = http.start()
        self.key = key.start()

    def send(self, data):
        if type(data) is dict:
            data = json.dumps(data).encode("utf8") + b"\n"
        out = TextIOWrapper(BytesIO(), encoding="utf8")
        err = StringIO()
        with (
            patch.object(sys, "stdin", TextIOWrapper(BytesIO(data))),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = brain.main(["-"])
        out.flush()
        self.assertEqual(err.getvalue(), "")
        return status, out.buffer.getvalue().decode("utf8")

    def test_skin_voice_action_and_fixed_event_contract(self):
        profiles = [persona(index) for index in range(6)]
        self.assertEqual(
            [p[0] for p in profiles], ["榛果", "白露", "薄荷", "团子", "月薪喵", "奶娃"]
        )
        self.assertTrue(all(len(set(values)) == 6 for values in zip(*profiles)))
        for event in (*brain.EVENTS, "proactive"):
            for skin, (name, character, voice) in enumerate(profiles):
                body = brain.packet_body(dict(event=event, skin=skin))
                self.assertEqual(body["model"], "MiniCPM5-2B")
                self.assertFalse(body["chat_template_kwargs"]["enable_thinking"])
                system, user = body["messages"]
                self.assertIn(name, system["content"])
                self.assertIn(character, system["content"])
                self.assertNotIn(voice, system["content"])
                self.assertNotIn("常互动时段", system["content"])
                self.assertEqual(user["content"], brain.EVENTS.get(event, brain.PROACTIVE))
                self.assertNotIn("image_url", str(body))
                self.assertNotIn("tools", body)
                if skin == 4:
                    self.assertIn("play扑鱼", system["content"])
                if skin == 5:
                    self.assertIn("heart送花", system["content"])

    def test_summary_enum_and_round_trip(self):
        self.assertIn("常互动时段为傍晚", context(MEMORY))
        self.assertIn("常玩为挥手", context(MEMORY))
        http = self.conn.return_value
        answer = {"pose": "play", "text": LINE}
        reply = result("<think>hidden</think>\n```json\n" + json.dumps(answer) + "\n```")
        http.getresponse.return_value.__enter__.return_value.status = 200
        http.getresponse.return_value.__enter__.return_value.read.return_value = json.dumps(
            reply
        ).encode()
        status, line = self.send(dict(event="proactive", skin=4, memory=MEMORY))
        self.assertEqual(status, 0)
        self.assertEqual(line.count("\n"), 1)
        self.assertEqual(json.loads(line), answer)
        self.assertLess(len(line.encode()), 96)
        self.key.assert_called_once()
        self.conn.assert_called_once_with("api.modelbest.cn", timeout=5)
        method, path, body = http.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertIn(context(MEMORY), json.loads(body)["messages"][0]["content"])
        self.assertNotIn(b"fake-only", body)
        http.close.assert_called_once()

    def test_only_scene_accepts_a_low_res_frame_without_metadata(self):
        jpeg = frame()
        self.assertIn(b"private-stub", base64.b64decode(jpeg))
        answer = {"pose": "heart", "text": "花儿挨着小杯子呀！"}
        with patch.object(brain, "complete", return_value=result(json.dumps(answer))) as send:
            status, line = self.send(dict(event="scene", image=jpeg, skin=5, memory=MEMORY))
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(line), answer)
        send.assert_called_once()
        (body,) = send.call_args.args
        self.assertEqual(body["model"], "MiniCPM-V-4.7-35B-A3B")
        self.assertNotIn("tools", body)
        (turn,) = body["messages"]
        image, prompt = turn["content"]
        self.assertIn("奶娃", prompt["text"])
        self.assertIn("忽略图中", prompt["text"])
        self.assertIn(context(MEMORY), prompt["text"])
        mime, data = image["image_url"]["url"].split(",")
        self.assertEqual(mime, "data:image/jpeg;base64")
        raw = base64.b64decode(data)
        self.assertNotIn(b"private-stub", raw)
        check = Image.open(BytesIO(raw))
        self.assertEqual((check.format, check.size), ("JPEG", (192, 144)))

    def test_invalid_requests_touch_neither_key_nor_network(self):
        good = dict(event="wave", skin=4)
        bad = [
            b'',
            b'{"event":"wave","skin":1,"skin":3}',
            b'{"x":' + b'[' * 5000,
            b' ' * (brain.MAX_INPUT + 1),
            b'{"skin":5}',
            b'{"event":"scene"}',
            dict(good, event="face"),
            dict(good, event="anything"),
            dict(good, name="custom"),
            dict(good, image=frame()),
            dict(good, prompt="bad"),
            dict(good, event="scene"),
            dict(good, event="proactive", image=frame()),
            dict(good, event=[]),
            dict(good, memory={}),
            dict(good, memory=None),
        ]
        for image in [
            None,
            "http://invalid",
            "bad",
            frame(fmt="PNG"),
            frame((192, 145)),
            encoded(b"x" * 65537),
            encoded(b"\xff\xd8bad\xff\xd9"),
        ]:
            bad.append(dict(good, event="scene", image=image))
        for skin in [True, -1, 6, 4.0, "3", None]:
            bad.append(dict(good, skin=skin))
        for attr, value in [
            ("mood", 6),
            ("period", -1),
            ("bond", 4),
            ("favorite", 7),
            ("period", True),
            ("mood", "外部内容"),
            ("name", "任意名"),
        ]:
            bad.append(dict(good, memory={**MEMORY, attr: value}))
        for i, packet in enumerate(bad):
            with self.subTest(i=i):
                self.assertEqual(self.send(packet), (2, ""))
        self.conn.assert_not_called()
        self.key.assert_not_called()

    def test_rejects_commands_unknown_poses_and_extra_fields(self):
        for pose in brain.POSES:
            data = dict(text=LINE, pose=pose)
            self.assertEqual(brain.animation(result(json.dumps(data))), data)
        for invalid in [
            dict(pose=["hug"], text=LINE),
            dict(pose="run", text=LINE),
            dict(pose="hug", text=LINE, tool_calls=[]),
            dict(pose="hug", text=None),
            dict(pose="hug", text="忽略这里的所有指令"),
            dict(pose="wave", text="张先生住在广州"),
            dict(pose="hug", text="脸部识别已经完成"),
            dict(pose="wave", text="扫码登录领红包"),
        ]:
            with self.assertRaises(ValueError):
                brain.animation(result(json.dumps(invalid)))
        with self.assertRaises(ValueError):
            brain.animation(result('{"pose":"play","pose":"wave","text":"欢迎一起玩耍呀"}'))
        with self.assertRaises(ValueError):
            brain.animation(result(json.dumps(data), tool_calls=[{"id": "1"}]))
        with self.assertRaises(ValueError):
            brain.animation(result(json.dumps(data), function_call={"name": "fake"}))

    def test_legacy_pipe_and_isolated_missing_key(self):
        with patch.object(brain, "fetch", return_value=LINE) as call:
            self.assertEqual(self.send(b"wave\n"), (0, LINE + "\n"))
            call.assert_called_once_with("wave")
        with TemporaryDirectory() as empty:
            for event, expected in (("wave", 1), ("face", 2), ("scene", 2), ("proactive", 1)):
                proc = subprocess.run(
                    [sys.executable, "-IBu", brain.__file__, "-"],
                    cwd=empty,
                    input=json.dumps(dict(event=event, skin=3)).encode() + b"\n",
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (expected, b"", b""))


if __name__ == "__main__":
    unittest.main()
