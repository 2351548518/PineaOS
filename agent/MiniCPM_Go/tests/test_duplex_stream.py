"""Synthetic O5 response timing, microphone and speech-interrupt tests."""

import asyncio
import base64
import json
from pathlib import Path
import socket
import struct
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ambient_voice as voice
from live import Live


class Acoustic(unittest.TestCase):
    def evaluate(self, seq, ref=1700):
        gate = voice.NearEnd()
        return [i for i, v in enumerate(seq) if gate.native(v, (7000, 0, 220, ref), i / 10)]

    def test_residual_echo_and_transient_do_not_interrupt(self):
        for n in range(1, 5):
            self.assertFalse(self.evaluate([0.004] * 10 + [0.11] * n + [0.003] * 9))
        self.assertFalse(self.evaluate([0.041] * 44))
        self.assertFalse(self.evaluate([0.003] * 9 + [0.08] * 37, 0))

    def test_real_new_sustained_onset_only_once(self):
        self.assertEqual(self.evaluate([0.004] * 10 + [0.10] * 42), [14])

    def test_voice_activity_needs_multiple_frames_and_live_microphone(self):
        v = Live()
        pcm = struct.pack("<hh", 3000, -3000) * 800
        v.muted = True
        for _ in range(5):
            v.heard(pcm)
        self.assertLess(v._voice_at, 0)
        v.muted = False
        v.heard(bytes(3200))
        v.heard(pcm)
        self.assertLess(v._voice_at, 0)
        v.heard(pcm)
        self.assertGreaterEqual(v._voice_at, 0)

    @unittest.skipUnless(hasattr(socket, "SOCK_SEQPACKET"), "Board socket ABI")
    @unittest.skipUnless(
        hasattr(socket, "AF_UNIX") and hasattr(socket, "SOCK_SEQPACKET"),
        "Linux socket test on the board",
    )
    def test_full_socket_cannot_stall_the_microphone(self):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with a, b:
            a.setblocking(False)
            a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2048)
            captions = voice.Captions(a)
            for i in range(800):
                captions.meter(48, 7)
            self.assertEqual(b.recv(6), b"M0\x07")
            self.assertIsNone(captions.retry)
            captions.close()


class Media:
    def __init__(self):
        self.n = 0

    def playback(self):
        return (6400, 0, 220, 1800)

    async def read(self):
        await asyncio.Event().wait()

    async def write(self, data):
        self.n += 1


class Bursts(unittest.IsolatedAsyncioTestCase):
    async def test_done_between_packets_does_not_toggle_status(self):
        media = Media()
        audio = base64.b64encode(struct.pack("<f", 0.01) * 24000).decode()
        parts = iter(
            [
                {"type": "response.output.delta", "audio": audio, "kind": "audio"},
                {"type": "response.done"},
                {"type": "response.output.delta", "kind": "listen"},
                {"type": "response.output.delta", "audio": audio, "kind": "audio"},
                {"type": "session.closed"},
            ]
        )

        async def recv():
            return json.dumps(next(parts))

        ws = Mock(recv=recv)
        events = []
        await voice.converse(ws, media, Mock(), events.append, 1)
        self.assertEqual(media.n, 2)
        self.assertEqual(events.count("speaking"), 1)
        self.assertNotIn("listening", events)


if __name__ == "__main__":
    unittest.main()
