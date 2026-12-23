"""Offline FC wire, local queue and foreground handoff tests. No model/network/device."""

import asyncio
import base64
import io
import json
import os
import time
import unittest
import wave
from unittest.mock import patch

if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import harness
import live

# Handoff checks exercise the retained v53 frontend fixture. The shipping
# Rust launcher has no Python handoff API, even when app/ is first on sys.path.
from fixtures.legacy_ui import main
import panel
import protocol
import qa_voice


CODE = "先问我一个数字，收到回答后写代码用终端计算平方"
SCREEN = "请用代码计算 1 到 20 的和，根据结果打开跑分切换模式再去设置查看亮度"


class NativeStore:
    def __init__(self):
        self.sid = "4"
        self.row = None
        self.calls = []

    def call(self, route, **body):
        if route == "timeline":
            return {"session": {"id": self.sid}}
        if body.get("_sid") != self.sid:
            raise ValueError("stale")
        if route == "tasks" and body.get("op") == "get":
            assert body["id"] == self.row["id"]
            return self.row.copy()
        if route == "record":
            return {}
        assert route == "agent", route
        self.calls.append(body)
        if body["op"] == "local":
            assert not self.row
            self.row = dict(
                sid=self.sid, state="queued", verify="4", id="28", text=body["text"], output=""
            )
        else:
            assert body["op"] == "reply" and self.row["state"] == "paused"
            self.row.update(state="queued", output="")
        return dict(id="28")

    def ask(self):
        self.row.update(
            state="paused", output="请给我一个数字\n请在聊天框输入「继续任务 28 你的回答」"
        )


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.service = NativeStore()
        self.mode = self.enterContext(patch.object(harness, "execution_mode", return_value="full"))
        self.enterContext(patch.object(harness, "call", self.service.call))
        self.enterContext(patch.object(main, "call", self.service.call))
        self.agent = harness.VoiceAgent("4")

    def test_voxcpm_wav_sse(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(48000)
            wav.writeframes(bytes(48000))
        raw = data.getvalue()
        stream = b": noop\r\n\r\n"
        for key, payload in zip(("audio", "delta"), (raw[:33], raw[33:])):
            row = {"type": "speech.audio.delta", key: base64.b64encode(payload).decode("ascii")}
            stream += b"data: " + json.dumps(row).encode() + b"\r\n\r\n"
        done = b'data: {"type":"speech.audio.done"}\n\n'
        self.assertEqual(qa_voice.audio_data(io.BytesIO(stream + done)), raw)
        self.assertEqual(qa_voice.audio_data(io.BytesIO(raw)), raw)
        for bad in (stream, done, b'data: {"type":"error"}\n\n'):
            with self.assertRaises(ValueError):
                qa_voice.audio_data(io.BytesIO(bad))

    def test_foreground_only_tools(self):
        rows = list(protocol.foreground_tools())
        self.assertEqual([x["name"] for x in rows], ["go_agent", "go_reply"])
        self.assertTrue(all(x["name"] not in harness.SCHEMA for x in rows))
        self.assertTrue(all(list(x["parameters"]["properties"]) == ["utterance"] for x in rows))
        self.assertIn(
            "go_agent",
            protocol.init_packet(rows, wav=b"0")["payload"]["system"]["segments"][0]["text"],
        )
        self.assertNotIn(
            "go_agent",
            protocol.init_packet([], wav=b"0")["payload"]["system"]["segments"][0]["text"],
        )
        config = protocol.init_packet(list(harness.SCHEMA.values()) + rows, wav=b"x")["payload"][
            "system"
        ]
        for forbidden in ("go_sequence", "go_apps", "默认 70", "调亮度后摸宠物"):
            self.assertNotIn(forbidden, str(config))
        self.assertSetEqual(
            {row["function"]["name"] for row in config["tools"]}, set(protocol.FRONT_TOOLS)
        )

    def test_missing_receipt_uses_lookup_and_live_question_identity(self):
        calls = []

        def lost(route, **body):
            calls.append(body)
            if body["op"] == "lookup":
                self.assertEqual(body["request_id"], calls[-2]["request_id"])
                return {"id": "28"}
            self.service.call(route, **body)
            raise OSError("lost reply")

        with patch.object(harness, "call", side_effect=lost):
            self.agent.accept("a", "go_agent", CODE, 1, True)
        self.assertEqual([x["op"] for x in calls], ["local", "lookup"])
        self.service.row.update(
            state="paused", action="reply", question="数量？", output="等待回答"
        )
        self.assertIn("数量？", self.agent.observation())
        self.service.row["question"] = "地点？"
        with self.assertRaises(ValueError):
            self.agent.accept("b", "go_reply", "7", self.agent.question_at + 1, True)
        self.service.row.update(state="done", output="SECRET\n调度模型 不可信标记")
        self.assertNotIn("SECRET", self.agent.observation())

    def test_submit_once_answer_and_return_cloud_summary_only(self):
        agent = self.agent
        result = agent.accept("a", "go_agent", CODE, 1, True)
        self.assertEqual(result["state"], "queued")
        self.assertNotIn("source", result)
        self.assertEqual(agent.accept("a", "go_agent", CODE, 2, False), result)
        self.assertIn("error", agent.accept("b", "go_agent", CODE, 1, False))
        self.assertEqual(len(self.service.calls), 1)
        key = self.service.calls[0]["request_id"]
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(
            self.service.calls[0],
            dict(op="local", text="agent-goal " + CODE, _sid="4", request_id=key),
        )
        self.service.ask()
        self.assertIn("请给我一个数字", agent.observation())
        self.assertIsNone(agent.observation())
        with self.assertRaises(ValueError):
            agent.accept("c", "go_reply", "7", 2, False)
        with self.assertRaises(ValueError):
            agent.accept("untrusted", "go_reply", "7", agent.question_at + 0.5, False)
        self.assertEqual(
            agent.accept("d", "go_reply", "7", agent.question_at + 1, True)["id"], "28"
        )
        reply_key = self.service.calls[-1]["request_id"]
        self.assertNotEqual(key, reply_key)
        self.assertRegex(reply_key, r"^[0-9a-f]{32}$")
        self.assertEqual(
            self.service.calls[-1],
            dict(op="reply", id="28", text="7", _sid="4", request_id=reply_key),
        )
        self.service.row.update(
            state="done",
            reply_safe="yes",
            output="结果是49\n调度模型 xyz\n$ python3 calc.py\nbash → SECRET",
        )
        report = agent.observation()
        self.assertIn("结果是49", report)
        self.assertNotIn("SECRET", report)
        self.assertIsNone(agent.observation())
        with self.assertRaises(ValueError):
            agent.accept("e", "go_reply", "9", time.monotonic() + 3, True)

    def test_stale_session_question_and_revocation(self):
        a = self.agent
        a.accept("a", "go_agent", CODE, 1, True)
        self.service.ask()
        self.service.sid = "9"
        with self.assertRaises(ValueError):
            a.observation()
        self.service.sid = "4"
        a.observation()
        stamp = a.question_at
        self.mode.return_value = "ask"
        with self.assertRaises(ValueError):
            a.accept("b", "go_reply", "8", stamp + 1, False)
        self.mode.return_value = "full"
        self.service.row["output"] = "changed"
        with self.assertRaises(ValueError):
            a.accept("c", "go_reply", "9", stamp + 2, False)
        self.assertEqual(len(self.service.calls), 1)

    def test_handoff_and_stale_permission(self):
        agent = self.agent
        self.assertEqual(agent.accept("a", "go_agent", SCREEN, 1, True)["state"], "handoff")
        mic = live.Live()
        p = panel.Panel(self.service.call, mic)
        p.sid = "4"
        mic.active = True
        mic._handoff = ("4", None, None, time.monotonic(), "agent", agent.handoff)
        self.assertIsNone(main.receive_handoff(p, mic))
        self.assertFalse(self.service.calls)
        mic.active = False
        self.mode.return_value = "ask"
        with self.assertRaises(ValueError):
            main.receive_handoff(p, mic)
        self.assertFalse(self.service.calls)
        self.mode.return_value = "full"
        mic._handoff = ("4", None, None, time.monotonic(), "agent", agent.handoff)
        self.assertEqual(main.receive_handoff(p, mic), "home-os")
        self.assertEqual(
            self.service.calls, [dict(op="local", text="agent-goal " + SCREEN, _sid="4")]
        )
        self.assertIsNone(main.receive_handoff(p, mic))

    def test_unverified_save_requires_inspecting_utterance(self):
        text = "写程序统计订单，保存到 example.py 并运行"
        a = self.agent
        self.assertEqual(a.accept("a", "go_agent", text, 1, False)["state"], "review")
        mic = live.Live()
        p = panel.Panel(self.service.call, mic)
        p.sid = "4"
        mic._handoff = ("4", None, None, time.monotonic(), "agent", a.handoff)
        self.assertIsNone(main.receive_handoff(p, mic))
        self.assertEqual(p.item["body"], text)
        self.assertIn("O5 转述", p.item["title"])
        self.assertFalse(self.service.calls)
        p.render()
        p.handle("confirm-native")
        self.assertEqual(self.service.calls[0]["text"], "agent-goal " + text)

    def test_typed_screen_goals(self):
        for goal in (
            "打开跑分后点击第二项",
            "进入设置查看屏幕",
            "操作跑分，切换模式",
            "返回桌面",
            "读屏后点击当前选项",
            "看看屏幕",
            "查看桌面",
            "回到桌面",
            "启动跑分后切换模式",
        ):
            with self.subTest(goal=goal):
                self.assertTrue(panel.Panel._screen_goal(goal))
        for text in (
            "如何打开闹钟",
            "能不能查看屏幕",
            "不要点击",
            "请写一段代码，打开文件 abc.csv",
            "把「点击设置」保存为 note.txt",
            "进入目录后用终端计算",
        ):
            with self.subTest(text=text):
                self.assertFalse(panel.Panel._screen_goal(text))
        p = panel.Panel(self.service.call)
        p.sid = "4"
        self.assertEqual(p.submit_chat("先打开跑分，再点击第二项"), "home-os")
        self.assertEqual(self.service.calls[0]["text"], "agent-goal 先打开跑分，再点击第二项")

    def test_transcript_source_and_negative_guards(self):
        for tag in (
            "response.listen",
            "response.output.delta",
            "response.done",
            "response.spoken.delta",
            "response.input_text.delta",
            "response.input_audio_transcription.delta",
        ):
            self.assertIsNone(protocol.input_transcript(dict(type=tag, transcript="启动相机")))
        self.assertEqual(
            protocol.input_transcript(
                dict(type="input_audio_transcription.completed", transcript="不要打开")
            ),
            "不要打开",
        )
        with self.assertRaises(ValueError):
            self.agent.accept("a", "go_agent", "不要执行代码", 1, True)
        self.assertFalse(self.service.calls)


class TestRealtime(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, events, *, muted=False, background=False, speaking=False):
        store = NativeStore()
        controller = live.Live()
        controller.background = background
        controller.muted = muted
        controller._voice_at = time.monotonic() - (0.1 if speaking else 1.0)
        sent = asyncio.Event()
        answers = []

        class WS:
            async def send(self, packet):
                msg = json.loads(packet)
                if msg["type"] == "input.append":
                    sent.set()
                if msg["type"] == "input.tool_result":
                    answers.append(json.loads(msg["content"]))

            async def recv(self):
                await sent.wait()
                return json.dumps(events.pop(0) if events else {"type": "session.closed"})

        class Media:
            async def sample(self, owner):
                if sent.is_set():
                    await asyncio.sleep(5)
                return bytes(64000), None

        with (
            patch.object(harness, "execution_mode", return_value="full"),
            patch.object(harness, "call", store.call),
        ):
            h = harness.Harness("4", foreground=not background)
            await asyncio.wait_for(controller.converse(WS(), h, Media()), 1)
        return store, answers, controller

    def fc(self, utterance=CODE, name="go_agent", **extra):
        return {
            "type": "response.tool_call.done",
            "tool_call_id": "fc0",
            "call": {"name": name, "arguments": dict(utterance=utterance, **extra)},
        }

    async def test_foreground_wire_submission(self):
        event = {
            "type": "input_audio_transcription.completed",
            "input_id": "unit_000000",
            "transcript": CODE,
        }
        store, answers, v = await self.simulate([event, self.fc(), self.fc()])
        self.assertEqual(len(store.calls), 1)
        self.assertEqual(answers[0], answers[1])
        self.assertIn("已提交", v.agent_status)
        store, answers, v = await self.simulate([event, self.fc(name="go_heard")])
        self.assertFalse(store.calls)
        self.assertIsNone(v.take_handoff())
        self.assertIn("直接回答", answers[0]["message"])
        for text in ("我想学习写代码", "打开相机拍照", "终端执行命令", "7"):
            self.assertIsNone(harness.VoiceAgent.route("go_heard", {}, text, "待回答"))
            store, answers, v = await self.simulate(
                [dict(event, transcript=text), self.fc(text, name="go_heard")]
            )
            self.assertFalse(store.calls)
            self.assertIsNone(v.take_handoff())

    async def test_real_input_precedence(self):
        t = {
            "type": "conversation.item.input_audio_transcription.completed",
            "transcript": CODE,
            "input_id": "unit_000000",
        }
        store, answers, _ = await self.simulate([t, self.fc("打开相机")])
        self.assertEqual(store.calls[0]["text"], "agent-goal " + CODE)
        self.assertNotIn("source", answers[0])
        store, answers, v = await self.simulate([dict(t, transcript="不要执行代码"), self.fc()])
        self.assertFalse(store.calls)
        self.assertFalse(v.take_handoff())
        self.assertIn("error", answers[0])

    async def test_unbound_audio_does_not_authorize_actions_or_workflows(self):
        t = {"type": "input_audio_transcription.completed", "transcript": CODE}
        for events in ([], [t], [dict(t, input_id="unit_999999")]):
            store, answers, v = await self.simulate(events + [self.fc()])
            self.assertFalse(store.calls)
            self.assertEqual(answers[0]["state"], "review")
            self.assertEqual(v.take_handoff()[4:], ("agent", (CODE, "full", True, False)))
        for fc in (
            self.fc("打开相机拍照", name="go_apps", op="open", app="camera"),
            self.fc("取消", name="go_tasks", op="cancel", id=5),
            self.fc("修改", name="go_files", op="append", text="未授权"),
            self.fc("查看", name="go_sessions", op="list", id=13),
            self.fc("调节亮度", name="go_sequence", plan="settings,brightness:70"),
        ):
            store, answers, v = await self.simulate([dict(t, input_id="unit_000000"), fc])
            self.assertFalse(store.calls)
            self.assertIn("error", answers[0])
            self.assertIsNone(v.take_handoff())

    async def test_ordinary_conversation_and_camera_handoff(self):
        with patch.object(harness.Harness, "invoke", side_effect=AssertionError("legacy path")):
            store, answers, v = await self.simulate([self.fc("你好", name="go_heard")])
            self.assertIn("直接回答", answers[0]["message"])
            self.assertFalse(store.calls)
            self.assertIsNone(v.take_handoff())
            request = "打开相机拍照然后看看刚拍的那张照片"
            t = dict(
                type="input_audio_transcription.completed",
                input_id="unit_000000",
                transcript=request,
            )
            store, answers, v = await self.simulate([t, self.fc("打开相机")])
            self.assertFalse(store.calls)
            self.assertEqual(v.take_handoff()[4:], ("agent", (request, "full", True, True)))

    async def test_specialist_tools_are_isolated_and_review_actual_parameters(self):
        for fc in (
            self.fc("写笔记：周六去散步", name="go_note", text="周六去散步"),
            self.fc(
                "五分钟后提醒我喝水",
                name="go_tasks",
                op="add",
                kind="reminder",
                delay=300,
                text="喝水",
            ),
            self.fc("让团队讨论颜色", name="go_team", op="add", team="decision", text="讨论颜色"),
            self.fc("新建会话", name="go_sessions", op="new"),
            self.fc("新增一个计划步骤", name="go_plan", op="add", text="安排散步"),
        ):
            store, answers, v = await self.simulate([fc])
            self.assertFalse(store.calls)
            self.assertEqual(answers[0]["state"], "review")
            item = v.take_handoff()
            self.assertEqual(item[4], "workspace")
            name, args, mode = item[5]
            self.assertEqual(mode, "full")
            title, body = harness.voice_workspace_review(name, args)
            self.assertIn(args["utterance"], body)
            if name == "go_tasks":
                self.assertIn("300", body)
        for fc in (
            self.fc("不要写笔记", name="go_note", text="错"),
            self.fc("定时操作", name="go_tasks", op="add", kind="terminal", text="ls"),
            self.fc("团队协作", name="go_team", op="add", team="decision", text="MCP"),
            self.fc("你好", name="go_plan", op="done", id=3),
        ):
            store, answers, v = await self.simulate([fc])
            self.assertIn("error", answers[0])
            self.assertFalse(store.calls)
            self.assertIsNone(v.take_handoff())

    async def test_only_verbatim_explicit_note_can_use_original_full_mode(self):
        text = "请帮我记一条笔记：今天很开心"
        t = dict(
            type="input_audio_transcription.completed", input_id="unit_000000", transcript=text
        )
        with patch.object(harness, "request", return_value={"message": "已记录"}) as request:
            store, answers, v = await self.simulate(
                [t, self.fc(text, name="go_note", text="今天很开心")]
            )
            request.assert_called_once_with("note", dict(text="今天很开心", _sid="4"), limited=True)
            self.assertIsNone(v.take_handoff())
            store, answers, v = await self.simulate(
                [t, self.fc(text, name="go_note", text="其他内容")]
            )
            self.assertEqual(request.call_count, 1)
            self.assertEqual(v.take_handoff()[4], "workspace")

    async def test_no_authority_for_background_mute_overlap_or_model_chosen_job(self):
        for args, fc in [
            ({"background": True}, self.fc()),
            ({"muted": True}, self.fc()),
            ({"speaking": True}, self.fc()),
            ({}, self.fc(id="33")),
            ({}, self.fc(name="go_reply")),
        ]:
            store, answers, v = await self.simulate([fc], **args)
            self.assertIn("error", answers[0])
            self.assertFalse(store.calls)
            self.assertIsNone(v.take_handoff())

    async def test_screen_request_stays_with_local_owner(self):
        event = {
            "type": "input_audio_transcription.completed",
            "input_id": "unit_000000",
            "transcript": SCREEN,
        }
        store, answers, v = await self.simulate([event, self.fc(SCREEN)])
        self.assertEqual(answers[0]["state"], "handoff")
        self.assertNotIn(SCREEN, str(answers))
        self.assertFalse(store.calls)
        self.assertEqual(v.take_handoff()[-1][0], SCREEN)

    async def test_o5_followup_roundtrip(self):
        store = NativeStore()
        owner = live.Live()
        owner._voice_at = time.monotonic() - 1
        inbox = asyncio.Queue()
        packets = []
        reports = []
        initial = self.fc()
        answer_ready = asyncio.Event()

        class Media:
            async def sample(self, controller):
                await asyncio.sleep(0.012)
                return bytes(64000), None

        class WS:
            async def send(self, packet):
                msg = json.loads(packet)
                if msg["type"] == "input.append":
                    if not packets:
                        inbox.put_nowait(
                            dict(
                                type="input_audio_transcription.completed",
                                input_id=msg["input"]["input_id"],
                                transcript=CODE,
                            )
                        )
                        inbox.put_nowait(initial)
                    elif answer_ready.is_set():
                        answer_ready.clear()
                        inbox.put_nowait(
                            dict(
                                type="input_audio_transcription.completed",
                                input_id=msg["input"]["input_id"],
                                transcript="7",
                            )
                        )
                        inbox.put_nowait(
                            dict(
                                type="response.tool_call.done",
                                tool_call_id="fc1",
                                call=dict(name="go_reply", arguments=dict(utterance="7")),
                            )
                        )
                    packets.append(msg["input"]["input_id"])
                elif msg["type"] == "input.tool_result":
                    assert json.loads(msg["content"])["state"] == "queued"
                    if msg["tool_call_id"] == "fc0":
                        store.ask()
                    else:
                        store.row.update(
                            state="done",
                            reply_safe="yes",
                            output="算出 49\n调度模型 summary\n$ secret",
                        )
                elif msg["type"] == "input.standalone_event":
                    reports.append(msg["content"])
                    if len(reports) == 1:
                        # A slow question event must not stall input. Only
                        # the next real speech after that question can reply.
                        before = len(packets)
                        await asyncio.sleep(0.08)
                        assert len(packets) > before
                        owner._voice_at = time.monotonic()
                        answer_ready.set()
                    else:
                        inbox.put_nowait({"type": "session.closed"})

            async def recv(self):
                msg = await inbox.get()
                if msg.get("tool_call_id") == "fc1":
                    await asyncio.sleep(0.36)
                return json.dumps(msg)

        with (
            patch.object(harness, "execution_mode", return_value="full"),
            patch.object(harness, "call", store.call),
            patch.object(live, "call", store.call),
        ):
            await asyncio.wait_for(
                owner.converse(WS(), harness.Harness("4", foreground=True), Media()), 2
            )
        self.assertEqual([item["op"] for item in store.calls], ["local", "reply"])
        self.assertEqual(store.calls[-1]["id"], "28")
        self.assertIn("请给我一个数字", reports[0])
        self.assertIn("算出 49", reports[1])
        self.assertNotIn("secret", str(reports))
