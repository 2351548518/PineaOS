"""Offline verification. All network requests, devices and credentials are fake."""

import asyncio
import base64
import inspect
from io import BytesIO
import json
from pathlib import Path
import socket as unix
import struct
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import ambient_voice as voice
import pinea_device


def wave_data(rate=16000, frames=12000):
    stream = BytesIO()
    with wave.open(stream, "wb") as f:
        f.setparams((1, 2, rate, frames, "NONE", ""))
        f.writeframes(b"\x14\x00\x00\x00" * (frames // 2))
    return stream.getvalue()


class SSE(BytesIO):
    def __init__(self, data=None, status=200, done=True):
        payload = wave_data() if data is None else data
        packets = [
            {"type": "speech.audio.delta", key: base64.b64encode(piece).decode()}
            for key, piece in (("audio", payload[:100]), ("delta", payload[100:]))
        ]
        if done:
            packets.append({"type": "speech.audio.done"})
        super().__init__(
            b": ping\n" + b"".join(b"data: " + json.dumps(p).encode() + b"\n\n" for p in packets)
        )
        self.status = status


class PoseTests(unittest.TestCase):
    def test_split_cues_are_unique_and_bounded(self):
        pairs = {
            "highfive": "来碰个拳再击掌",
            "wave": "挥挥手",
            "hug": "我会给你一个拥抱",
            "heart": "送花",
            "dance": "跳个舞",
            "stretch": "伸个懒腰",
            "nap": "早点休息",
            "eat": "吃点心",
            "play": "游戏开始",
            "shy": "害羞啦",
            "angry": "哼哼",
            "wink": "秘密",
            "surprise": "竟然",
            "joy": "太棒啦",
            "nod": "没问题",
            "tilt": "看不清",
            "blink": "等一下",
            "talk": "好呀。",
        }
        pose = voice.Pose()
        for name, phrase in pairs.items():
            pose.reset()
            cues = [pose.feed(c) for c in phrase]
            self.assertEqual([v for v in cues if v], ["pose:" + name])
            self.assertIsNone(pose.feed("接下来换一个动作！"))
            self.assertFalse(pose.prefix)
        pose.reset()
        pose.feed("呀")
        for _ in range(30):
            pose.feed(" " * 4096)
            self.assertLessEqual(len(pose.prefix), 88)
        self.assertEqual(pose.feed("", final=True), "pose:talk")

    def test_arbitrary_payload_does_not_cross_status_channel(self):
        for message in (None, 87, {}, {"pose": "command"}, ["wave"]):
            self.assertIsNone(voice.Pose().feed(message))
        pose = voice.Pose()
        result = pose.feed("pose:NOW\nservice_error\nconnecting\n")
        self.assertEqual(result, "pose:talk")

    def test_live_duration_is_independent_of_tts_and_connection(self):
        self.assertEqual(voice.LIVE_SECONDS, 300)
        self.assertGreaterEqual(voice.LIVE_GUARD, 345)
        for target in (voice.talk, voice.converse):
            self.assertEqual(inspect.signature(target).parameters["seconds"].default, 300)
        self.assertEqual(voice.MAX_SECONDS, 12)


class SpeechTests(unittest.TestCase):
    def setUp(self):
        acquire = patch.object(pinea_device, "acquire")
        release = patch.object(pinea_device, "release")
        self.acquire = acquire.start()
        self.release = release.start()
        self.addCleanup(acquire.stop)
        self.addCleanup(release.stop)

    def test_full_duplex_releases_both_resources_after_interruption(self):
        req = {"mode": "talk", "skin": 0, "video_fd": 3}
        with patch.object(voice, "_run_with_audio", side_effect=TimeoutError) as talk:
            with self.assertRaises(TimeoutError):
                voice.run(req)
        self.acquire.assert_called_once_with("microphone", "speaker")
        talk.assert_called_once_with(req)
        self.release.assert_called_once_with(self.acquire.return_value)

    def test_busy_audio_stops_before_any_cloud_request(self):
        self.acquire.side_effect = OSError("busy")
        with patch.object(voice, "_run_with_audio") as run:
            with self.assertRaisesRegex(voice.VoiceFailure, "voice_device"):
                voice.run({"mode": "talk", "skin": 1, "video_fd": 3})
        run.assert_not_called()
        self.release.assert_not_called()

    def test_near_end_only_on_new_voice_after_quiet(self):
        gate = voice.NearEnd()
        self.assertFalse(gate.sample(0.08, False, 0.0))
        self.assertFalse(any(gate.sample(0.08, True, i / 10) for i in range(1, 18)))
        for i in range(18, 23):
            self.assertFalse(gate.sample(0.004, True, i / 10))
        self.assertFalse(gate.sample(0.08, True, 2.3))
        self.assertTrue(gate.sample(0.08, True, 2.4))
        self.assertFalse(any(gate.sample(0.08, True, i / 10) for i in range(25, 70)))
        for i in range(70, 74):
            self.assertFalse(gate.sample(0.003, True, i / 10))
        self.assertFalse(gate.sample(0.08, True, 7.4))
        self.assertTrue(gate.sample(0.08, True, 7.5))

    def test_invalid_action_has_no_side_effects(self):
        with patch.object(voice, "synthesize") as speak, patch.object(voice, "talk") as chat:
            for data in (
                [],
                {},
                {"mode": "talk", "skin": 4, "text": "禁止"},
                {"mode": "say", "skin": 4, "text": "(替换声音)你好"},
                {"mode": "talk", "skin": True, "video_fd": 3},
                {"mode": "talk", "skin": 6, "video_fd": 4},
                {"mode": "talk", "skin": 5},
                {"mode": "talk", "skin": 4, "video_fd": 0},
                {"mode": "talk", "skin": 4, "video_fd": True},
                {"mode": "talk", "skin": 1, "video": True},
                {"mode": "say", "skin": 3, "text": "哇" * 41},
                {"mode": "say", "skin": 5, "text": "记录\n回传"},
            ):
                with self.assertRaises(ValueError):
                    voice.run(data)
            speak.assert_not_called()
            chat.assert_not_called()
            self.acquire.assert_not_called()

    def test_all_roles_say_without_mic(self):
        text = "今天一起打个盹吧！"
        prompts = set()
        with (
            patch.object(voice, "read_key", return_value="fake-map-key"),
            patch.object(voice.http.client, "HTTPSConnection") as client,
            patch.object(voice, "open_duplex") as mic,
            patch.object(voice, "status") as status,
            patch.object(voice, "play_only") as play,
        ):
            conn = client.return_value
            for skin in range(6):
                conn.getresponse.return_value = SSE()
                voice.run({"skin": skin, "mode": "say", "text": text})
                method, path, body = conn.request.call_args.args
                headers = conn.request.call_args.kwargs["headers"]
                self.assertEqual((method, path), ("POST", "/v1/audio/speech"))
                self.assertEqual(headers["Authorization"], "Bearer fake-map-key")
                self.assertNotIn(b"fake-map-key", body)
                packet = json.loads(body)
                self.assertEqual(packet["model"], "VoxCPM2")
                self.assertEqual(set(packet), {"model", "response_format", "input"})
                self.assertEqual(packet["input"], "(" + voice.persona(skin)[2] + ")" + text)
                prompts.add(packet["input"])
                play.assert_called_with(16000, b"\x14\x00\x00\x00" * 6000)
                self.assertTrue(conn.getresponse.return_value.closed)
            mic.assert_not_called()
            self.assertEqual(
                [call.args for call in self.acquire.call_args_list], [("speaker",)] * 6
            )
            self.assertEqual(
                [call.args for call in self.release.call_args_list],
                [(self.acquire.return_value,)] * 6,
            )
            self.assertEqual(len(prompts), 6)
            self.assertEqual(
                [call.args[0] for call in status.call_args_list],
                ["connecting", "speaking", "done"] * 6,
            )
            self.assertEqual(conn.close.call_count, 6)

    def test_no_invalid_audio_or_redirection(self):
        for raw in (
            SSE(done=False),
            SSE(status=302),
            SSE(status=403),
            SSE(b"oops"),
            SSE(wave_data(rate=8000)),
            SSE(wave_data(frames=240000)),
            SSE(b"x" * (voice.MAX_AUDIO + 1)),
        ):
            with self.assertRaises((ValueError, wave.Error, EOFError)):
                voice.read_speech(raw)

    def test_playback_stream_only_closes_after_failure(self):
        import ctypes

        with patch.object(ctypes, "CDLL") as lib:
            alsa = lib.return_value
            alsa.snd_pcm_open.return_value = 0
            alsa.snd_pcm_set_params.return_value = 0
            alsa.snd_pcm_writei.side_effect = [100, -1]
            with self.assertRaises(OSError):
                voice.play_only(24000, bytes(8000))
            self.assertEqual(alsa.snd_pcm_open.call_args.args[1:], (b"plughw:0,1", 0, 0))
            self.assertEqual(alsa.snd_pcm_open.call_count, 1)
            alsa.snd_pcm_close.assert_called_once()
            alsa.snd_pcm_drain.assert_not_called()


class FakeWS:
    def __init__(self, events):
        self.events = list(events)
        self.sent = []
        self.uploaded = asyncio.Event()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def send(self, packet):
        self.sent.append(json.loads(packet))
        if self.sent[-1]["type"] == "input.append":
            self.uploaded.set()

    async def recv(self):
        if not self.events:
            await asyncio.Event().wait()
        event = self.events.pop(0)
        if event.get("kind") == "audio":
            await asyncio.wait_for(self.uploaded.wait(), 1)
        return json.dumps(event)


class TalkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("needs NumPy")
        self.enterContext(patch.object(voice, "read_key", return_value="synthetic"))
        self.enterContext(patch.object(voice, "GO", Mock()))
        voice.GO.__truediv__ = Mock(return_value=Mock(read_bytes=wave_data))
        self.connected = [{"type": "session.queue_done"}, {"type": "session.created"}]
        self.audio = Mock(read=AsyncMock(return_value=b"\x00\x01" * 1600), write=AsyncMock())
        self.device = Mock(return_value=self.audio)
        self.states = []
        self.frames = asyncio.Queue()
        self.frames.put_nowait(jpeg())

    def socket(self, events):
        socket = FakeWS(events)
        self.connect = Mock(return_value=socket)
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "websockets": SimpleNamespace(connect=self.connect),
                    "websockets.exceptions": SimpleNamespace(WebSocketException=ConnectionError),
                },
            )
        )
        return socket

    async def test_no_context_or_tools_distinct_voices(self):
        refs = set()
        for skin in range(6):
            payload = voice.init_packet(skin, wave_data())["payload"]
            self.assertEqual(
                set(payload),
                {
                    "config",
                    "system_prompt",
                    "ref_audio_base64",
                    "tts_ref_audio_base64",
                    "use_tts",
                    "max_slice_nums",
                },
            )
            self.assertEqual(payload["config"]["ls_decision_mode"], "binary")
            self.assertEqual(payload["tts_ref_audio_base64"], payload["ref_audio_base64"])
            self.assertNotIn("不看画面", payload["system_prompt"])
            name, personality, style = voice.persona(skin)
            for word in (name, personality, style):
                self.assertIn(word, payload["system_prompt"])
            refs.add(payload["ref_audio_base64"])
        self.assertEqual(len(refs), 6)

    async def test_rejected_handshake_never_opens_hardware(self):
        for events in (
            [{"type": "session.created"}],
            [{"type": "session.queue_done"}, {"type": "error"}],
        ):
            self.socket(events)
            self.frames.put_nowait(jpeg())
            with self.assertRaises(voice.ServiceError):
                await voice.talk(4, self.states.append, self.frames.get, device=self.device)
            self.connect.assert_called_once()
            self.device.assert_not_called()

    async def test_text_deltas_choose_one_pose_each_turn_without_transcript(self):
        events = self.connected + [
            {"type": "response.output.delta", "kind": "listen", "transcript": "我生气了"},
            {"type": "response.output.delta", "kind": "text", "text": "来给你个拥"},
            {"type": "response.output.delta", "kind": "text", "delta": "抱，然后去跳舞吧"},
            {"type": "response.output.delta", "kind": "text", "text": "快来击掌"},
            {"type": "response.output.delta", "kind": "listen"},
            {"type": "response.output_text.delta", "delta": "再给你挥挥手"},
            {"type": "response.done"},
            {"type": "response.output.delta", "kind": "text", "data": "陪你呀"},
            {"type": "response.output.delta", "kind": "listen"},
            {"type": "session.closed", "reason": "client_closed"},
        ]
        socket = self.socket(events)
        self.audio.read.side_effect = asyncio.Event().wait
        await voice.talk(4, self.states.append, self.frames.get, device=self.device)
        self.assertEqual(self.states, ["listening", "pose:hug", "pose:wave", "pose:talk"])
        self.assertEqual(
            [packet["type"] for packet in socket.sent], ["session.init", "session.close"]
        )
        self.audio.close.assert_called_once()

    async def test_retry_only_opens_one_session_and_mic(self):
        ws = self.socket(self.connected + [{"type": "session.closed"}])
        self.connect.side_effect = [ConnectionRefusedError(), ws]
        self.audio.read.side_effect = asyncio.Event().wait
        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as delay:
            await voice.talk(4, self.states.append, self.frames.get, device=self.device)
        delay.assert_awaited_once_with(2)
        self.assertEqual(self.connect.call_count, 2)
        self.device.assert_called_once()
        self.audio.close.assert_called_once()
        self.assertEqual([packet["type"] for packet in ws.sent], ["session.init", "session.close"])

    async def test_service_timeout_not_reported_as_local_end(self):
        for reason, error in (
            ("timeout", voice.SessionTimeout),
            ("worker_removed", voice.ServiceError),
            ("input_mode_error", voice.ServiceError),
        ):
            self.audio.reset_mock()
            self.frames.put_nowait(jpeg())
            self.socket(self.connected + [{"type": "session.closed", "reason": reason}])
            self.audio.read.side_effect = asyncio.Event().wait
            with self.assertRaises(error) as failure:
                await voice.talk(5, self.states.append, self.frames.get, device=self.device)
            self.assertIs(type(failure.exception), error)
            self.audio.close.assert_called_once()

    async def test_out_of_bounds_duration_does_not_open_media(self):
        for seconds in (0, 300.1):
            self.socket(self.connected)
            with self.assertRaises(ValueError):
                await voice.talk(
                    5, self.states.append, self.frames.get, device=self.device, seconds=seconds
                )
            self.device.assert_not_called()
            self.connect.assert_not_called()

    async def test_one_frame_and_one_second_per_unit_no_history(self):
        async def chunk():
            await asyncio.sleep(0)
            return b"\x00\x01" * 1600

        self.audio.read.side_effect = chunk
        enc = base64.b64encode(struct.pack("<ff", 0.5, 2)).decode()
        socket = self.socket(
            self.connected
            + [
                {"type": "response.output.delta", "kind": "audio", "audio_base64": enc},
                {"type": "response.output.delta", "kind": "listen", "transcript": "应丢弃"},
                {"type": "session.closed"},
            ]
        )
        await asyncio.sleep(0.025)  # Windows may round adjacent monotonic stamps.
        latest = jpeg(color="red")
        self.frames.put_nowait(latest)
        await voice.talk(4, self.states.append, self.frames.get, device=self.device)
        self.assertEqual(self.states, ["listening", "speaking", "listening"])
        self.assertEqual(socket.sent[0]["type"], "session.init")
        self.assertEqual(socket.sent[-1]["type"], "session.close")
        packet = socket.sent[1]["input"]
        self.assertEqual(set(packet), {"audio", "video_frames"})
        self.assertEqual(packet["video_frames"], [base64.b64encode(latest[9:]).decode()])
        self.assertTrue(voice.REALTIME.endswith("?model=minicpm-o5-realtime&mode=video"))
        self.assertEqual(len(base64.b64decode(packet["audio"])), 64000)
        self.assertNotIn("应丢弃", str(socket.sent))
        self.assertEqual(self.connect.call_args.args[0], voice.REALTIME)
        self.assertIsNone(self.connect.call_args.kwargs["proxy"])
        self.audio.write.assert_awaited_once_with(struct.pack("<hh", 16383, 32767))
        self.audio.close.assert_called_once()

    async def test_timeout_stops_devices_and_sends_close(self):
        self.audio.read.side_effect = asyncio.Event().wait
        socket = self.socket(self.connected)
        await voice.talk(5, self.states.append, self.frames.get, device=self.device, seconds=0.02)
        self.assertEqual(self.states, ["listening"])
        self.audio.close.assert_called_once()
        self.assertEqual(socket.sent[-1], {"type": "session.close"})

    async def test_tool_or_malformed_output_aborts_without_playback(self):
        nan = base64.b64encode(struct.pack("<f", float("nan"))).decode()
        for bad in (
            {"type": "response.tool_call.done"},
            {"type": "response.output_audio.delta", "audio": nan},
        ):
            self.audio.reset_mock()
            self.audio.read.side_effect = asyncio.Event().wait
            self.socket(self.connected + [bad])
            self.frames.put_nowait(jpeg())
            with self.assertRaises(voice.ServiceError):
                await voice.talk(4, self.states.append, self.frames.get, device=self.device)
            self.audio.write.assert_not_awaited()
            self.audio.close.assert_called_once()

    async def test_no_camera_or_invalid_frame_never_connects(self):
        for data in (b"", b"J", b"Ix", jpeg(size=(192, 144)), b"J" + bytes(131081)):
            self.socket(self.connected)
            frames = asyncio.Queue()
            frames.put_nowait(data)
            with self.assertRaises(voice.CameraError):
                await voice.talk(4, self.states.append, frames.get, device=self.device)
            self.device.assert_not_called()
            self.connect.assert_not_called()
        stale = voice.Video(frames.get)
        stale.when = time.monotonic() - 2.01
        stale.jpeg = b"anything"
        self.assertRaises(voice.CameraError, stale.current)

    async def test_lost_video_cancels_microphone_and_closes_session(self):
        ws = self.socket(self.connected)

        def disconnect():
            self.frames.put_nowait(b"")
            return self.audio

        self.audio.read.side_effect = asyncio.Event().wait
        with self.assertRaises(voice.CameraError):
            await voice.talk(3, self.states.append, self.frames.get, device=disconnect)
        self.audio.close.assert_called_once()
        self.assertEqual(ws.sent[-1], {"type": "session.close"})

    async def test_tap_or_near_end_interrupts_but_residual_echo_does_not(self):
        for tap in (True, False):
            self.audio.reset_mock()
            self.states.clear()
            playing, cut = asyncio.Event(), asyncio.Event()
            self.audio.silence.side_effect = cut.set
            self.frames.put_nowait(jpeg())
            n = 0

            async def read():
                nonlocal n
                await playing.wait()
                n += 1
                if n > 10:
                    await asyncio.Event().wait()
                if n < 3:  # faint residue from the speaker
                    self.audio.silence.assert_not_called()
                    return struct.pack("<h", 45) * 1600
                if tap and n == 3:
                    self.frames.put_nowait(b"I")
                    await cut.wait()
                return struct.pack("<h", 1800) * 1600

            self.audio.read.side_effect = read

            async def write(_):
                playing.set()
                await cut.wait()

            self.audio.write.side_effect = write
            ws = self.socket([])
            audio = {
                "type": "response.output.delta",
                "kind": "audio",
                "audio": base64.b64encode(struct.pack("<f", 0.2)).decode(),
            }
            events = self.connected + [
                audio,
                audio,
                {"type": "response.output.delta", "kind": "listen"},
                {"type": "session.closed"},
            ]

            async def recv():
                if len(events) == 2:
                    await ws.uploaded.wait()
                return json.dumps(events.pop(0))

            ws.recv = recv
            await asyncio.wait_for(
                voice.talk(3, self.states.append, self.frames.get, device=self.device), 2
            )
            self.assertTrue(ws.sent[1]["input"]["force_listen"])
            self.assertTrue(any(base64.b64decode(ws.sent[1]["input"]["audio"])))
            self.assertEqual(self.states.count("interrupted"), 1)
            self.audio.write.assert_awaited_once()
            self.audio.silence.assert_called_once()
            self.audio.close.assert_called_once()

    @unittest.skipUnless(
        hasattr(unix, "SOCK_SEQPACKET") and hasattr(unix, "AF_UNIX"), "Unix socket pair"
    )
    async def test_local_packet_socket(self):
        left, right = unix.socketpair(unix.AF_UNIX, unix.SOCK_SEQPACKET)
        with left, right:
            left.send(jpeg())
            self.socket(self.connected + [{"type": "session.closed"}])
            self.audio.read.side_effect = asyncio.Event().wait
            await voice.from_socket(3, self.states.append, right, device=self.device)
            self.audio.close.assert_called_once()


def jpeg(size=(640, 480), color="blue"):
    from PIL import Image

    stream = BytesIO()
    Image.new("RGB", size, color).save(stream, format="JPEG")
    return b"J" + struct.pack("!d", time.monotonic()) + stream.getvalue()
