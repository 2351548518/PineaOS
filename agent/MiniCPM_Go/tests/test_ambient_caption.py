"""Offline caption tests. All events, credentials, images and devices are fake."""

import asyncio
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
import ambient_voice as voice
import test_ambient_voice as fixtures


class Wire:
    def __init__(self):
        self.blocked = False
        self.packets = []

    def send(self, packet):
        if self.blocked:
            raise BlockingIOError()
        self.packets.append(packet)
        return len(packet)


class Captions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.wire = Wire()
        self.c = voice.Captions(self.wire)
        self.addCleanup(self.c.close)

    def test_rolling_unicode_window_and_turn_boundary(self):
        self.c.pet(" 你好，Mini", 1)
        self.c.pet("CPM ", 2)
        self.c.pet(" 5\n\t ✔\x00\u202e\ud800", 3)
        self.assertEqual(self.wire.packets[-1].decode(), "P你好，MiniCPM 5 ✔")
        self.c.pet("新一轮", 6.1)
        self.assertEqual(self.wire.packets[-1].decode(), "P新一轮")
        self.c.user(" 这是问题？ ")
        self.assertEqual(self.wire.packets[-1].decode(), "U这是问题？")
        self.c.pet("回答", 6.2)
        self.assertEqual(self.wire.packets[-1].decode(), "P回答")
        self.c.pet("🧸" * 4096, 6.3)
        self.assertEqual(self.wire.packets[-1].decode(), "P" + "🧸" * 160)
        self.assertEqual(len(self.wire.packets[-1]), 641)
        self.c.interrupt()
        self.assertEqual(self.wire.packets[-1], b"C")
        self.c.pet("重来", 6.6)
        self.assertEqual(self.wire.packets[-1].decode(), "P重来")

    def test_ignored_metadata_and_peer_shutdown(self):
        for item in (None, {"text": "not spoken"}, False, 42, [], "", "\x00"):
            self.c.pet(item, 0)
            self.c.user(item)
        self.assertFalse(self.wire.packets)
        self.wire.send = Mock(side_effect=BrokenPipeError())
        self.c.pet("丢弃", 1)
        self.assertFalse(self.c.pending or self.c.text or self.c.retry)

    async def test_latest_snapshot_survives_backpressure(self):
        self.wire.blocked = True
        for i in range(1000):
            self.c.pet(str(i % 10), 1)
        self.assertEqual(len(self.c.pending), 161)
        self.assertFalse(self.wire.packets)
        self.wire.blocked = False
        await asyncio.sleep(0.13)
        self.assertEqual(self.wire.packets, [b"P" + b"0123456789" * 16])
        self.assertFalse(self.c.retry or self.c.pending)

    async def test_interrupt_replaces_blocked_text_and_shutdown_cancels_retry(self):
        self.wire.blocked = True
        self.c.pet("不能回显", 3)
        self.c.interrupt()
        self.c.user("新提问")
        self.wire.blocked = False
        await asyncio.sleep(0.13)
        self.assertEqual(self.wire.packets, [b"C", "U新提问".encode()])
        self.wire.blocked = True
        self.c.pet("不能回显", 5)
        timer = self.c.retry
        self.c.close()
        self.assertTrue(timer.cancelled())
        self.assertFalse(self.c.pending or self.c.text)

    async def replay(self, events):
        try:
            import numpy
        except ImportError:
            self.skipTest("needs NumPy")
        video = SimpleNamespace()
        media = Mock(read=asyncio.Event().wait)
        events = iter(events)

        async def recv():
            event = next(events)
            if event == "interrupt":
                video.on_cut()
                event = next(events)
            return json.dumps(event)

        captured = StringIO()
        with redirect_stdout(captured), redirect_stderr(captured):
            await voice.converse(
                SimpleNamespace(recv=recv), media, video, voice.status, seconds=1, captions=self.c
            )
        return captured.getvalue().splitlines()

    async def test_only_public_output_and_explicit_transcript_reach_display(self):
        out = await self.replay(
            [
                {"type": "response.think.delta", "text": "隐藏"},
                {"type": "response.think.end", "full_text": "隐藏"},
                {"type": "response.output.delta", "kind": "think", "delta": "隐藏"},
                {"type": "response.tool_call.delta", "text": "隐藏"},
                {"type": "response.output_text.delta", "kind": "think", "text": "隐藏"},
                {"type": "response.listen", "text": "隐藏"},
                {"type": "response.output.delta", "kind": "listen", "transcript": "你看见什么？"},
                {"type": "response.output.delta", "kind": "text", "text": "看见"},
                {"type": "response.listen"},
                {"type": "response.output_text.delta", "delta": "一只"},
                {"type": "response.done", "transcript": "隐藏"},
                {"type": "response.output.delta", "kind": "text", "data": "猫咪。"},
                {"type": "session.closed"},
            ]
        )
        self.assertEqual(
            [packet.decode() for packet in self.wire.packets],
            ["U你看见什么？", "P看见", "P看见一只", "P看见一只猫咪。"],
        )
        self.assertEqual(out, ["pose:talk"] * 3)

    async def test_interruption_suppresses_in_flight_text(self):
        out = await self.replay(
            [
                {"type": "response.output.delta", "kind": "text", "text": "挥挥手"},
                "interrupt",
                {"type": "response.output.delta", "kind": "text", "text": "旧回复"},
                {"type": "response.listen", "transcript": "旧转写"},
                {"type": "session.closed"},
            ]
        )
        self.assertEqual(self.wire.packets, ["P挥挥手".encode(), b"C"])
        self.assertEqual(out, ["pose:wave", "interrupted"])

    @unittest.skipUnless(
        hasattr(socket, "SOCK_SEQPACKET") and hasattr(socket, "AF_UNIX"), "Unix socket pair"
    )
    async def test_bidirectional_sequence_packets(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("needs NumPy")
        audio = Mock(read=asyncio.Event().wait)
        ws = fixtures.FakeWS(
            [
                {"type": "session.queue_done"},
                {"type": "session.created"},
                {"type": "response.output.delta", "kind": "listen", "transcript": "你好"},
                {"type": "response.output.delta", "kind": "text", "text": "挥手"},
                {"type": "session.closed"},
            ]
        )
        modules = {
            "websockets": SimpleNamespace(connect=Mock(return_value=ws)),
            "websockets.exceptions": SimpleNamespace(WebSocketException=ConnectionError),
        }
        states = []
        left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with (
            left,
            right,
            patch.dict(sys.modules, modules),
            patch.object(voice, "read_key", return_value="synthetic"),
            patch.object(voice, "GO", Mock()),
        ):
            voice.GO.__truediv__ = Mock(return_value=Mock(read_bytes=fixtures.wave_data))
            left.send(fixtures.jpeg())
            await voice.from_socket(4, states.append, right, device=lambda: audio)
            left.setblocking(False)
            self.assertEqual(left.recv(642).decode(), "U你好")
            self.assertEqual(left.recv(642).decode(), "P挥手")
            self.assertRaises(BlockingIOError, left.recv, 642)
        self.assertEqual(states, ["listening", "pose:wave"])
        self.assertEqual([e["type"] for e in ws.sent], ["session.init", "session.close"])
        audio.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
