"""Deterministic, local-only checks for the O5 camera side channel."""

from collections import deque
from io import BytesIO
import errno
from pathlib import Path
import socket
import struct
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
import weakref

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ambient_sensor as sensor


class Harness:
    """The sender has one camera, a fake monotonic clock and a private pipe."""

    def __init__(self):
        self.now = 10.0
        self.inbox = deque()
        self.events = deque()
        self.sent = []
        self.detector = []
        self.compressions = []
        self.kept = []
        self.on_encode = self.on_read = None
        self.pressure = False
        out = BytesIO()
        Image.new("RGB", (640, 480), "#4488dd").save(out, "JPEG")
        self.jpeg = out.getvalue()
        self.engine = NS(interval=0.05, step=self.step, hand_status="", reset_observations=Mock())

    def setblocking(self, value):
        assert value is False

    def recv(self, count):
        if not self.inbox:
            raise BlockingIOError
        return self.inbox.popleft()[:count]

    def sendmsg(self, parts):
        return self.send(b"".join(parts))

    def send(self, packet):
        if self.pressure and packet != b"ready":
            raise BlockingIOError
        self.sent.append((self.now, packet))
        return len(packet)

    def wait(self, delay=0):
        if self.inbox:
            return True
        if self.events and self.events[0][0] <= self.now + delay:
            at, data = self.events.popleft()
            self.now = max(self.now, at)
            self.inbox.extend(data)
            return True
        self.now += delay
        return False

    def step(self, frame):
        self.detector.append(self.now)

    def encode(self, quality):
        self.compressions.append((self.now, quality))
        if self.on_encode:
            self.on_encode()
        return NS(to_bytes=lambda: self.jpeg)

    def read(self, block_ms):
        if self.on_read:
            self.on_read()
        frame = Frame(
            width=lambda: 640,
            height=lambda: 480,
            to_jpeg=self.encode,
            resize=lambda w, h: NS(to_bytes=lambda copy: bytes(w * h * 3)),
        )
        self.kept.append(weakref.ref(frame))
        return frame

    def run(self, *changes):
        self.events.extend((10.0 + delay, commands) for delay, *commands in changes)
        with patch.object(sensor, "_stop", lambda link, delay=0: link.wait(delay)):
            sensor.serve(self, self.engine, self, clock=lambda: self.now)
        assert all(item() is None for item in self.kept)

    def packets(self, prefix):
        return [(at, data) for at, data in self.sent if data.startswith(prefix)]


class Frame:
    def __init__(self, **fields):
        self.__dict__.update(fields)


class Video(unittest.TestCase):
    def test_preview_alone_never_encodes(self):
        h = Harness()
        h.run((0.08, b"P1"), (1.1, b"p"), (1.5, b""))
        self.assertGreaterEqual(len(h.detector), 29)
        self.assertIn(len(h.packets(b"P1")), (10, 11))
        self.assertFalse(h.compressions or h.packets(b"J"))

    def test_video_only_when_requested_two_hz_and_one_owner(self):
        h = Harness()
        h.run((0.04, b"P7"), (0.21, b"V\x00"), (1.89, b"v"), (2.2, b"p"), (2.5, b""))
        output = h.packets(b"J")
        self.assertGreaterEqual(len(output), 3)
        self.assertLessEqual(len(output), 4)
        self.assertTrue(all(10.35 <= when < 11.89 for when, _ in output))
        for (start, _), (end, _) in zip(output, output[1:]):
            self.assertTrue(0.499 <= end - start <= 0.551)
        for when, data in output:
            self.assertEqual(data[:2], b"J\x00")
            self.assertEqual(struct.unpack("!d", data[2:10])[0], when)
            self.assertLessEqual(len(data), 131082)
            self.assertEqual(Image.open(BytesIO(data[10:])).size, (640, 480))
        thumbnails = h.packets(b"P7")
        self.assertGreaterEqual(len(thumbnails), 20)
        self.assertTrue(all(len(data) == 2 + 192 * 144 * 3 for _, data in thumbnails))
        self.assertTrue(any(now < 10.21 for now in h.detector))
        self.assertTrue(any(now >= 12.04 for now in h.detector))
        self.assertFalse(any(10.21 <= now < 12.03 for now in h.detector))
        self.assertEqual(h.engine.reset_observations.call_count, 2)

    def test_no_packets_on_superseded_consent(self):
        h = Harness()
        h.run((0.04, b"V5", b"v"), (0.75, b""))
        self.assertFalse(h.compressions or h.packets(b"J"))
        for stop in (b"v", b"", b"V2"):
            h = Harness()

            def switch():
                h.on_encode = None
                h.inbox.append(stop)

            h.on_encode = switch
            h.run((0.1, b"V1"), (1.25, b""))
            self.assertTrue(h.compressions)
            self.assertFalse(h.packets(b"J1"))
            self.assertEqual(bool(h.packets(b"J2")), stop == b"V2")
            self.assertFalse(h.packets(b"P"))

    def test_no_unapproved_frame_after_switch_during_read(self):
        h = Harness()

        def switch():
            if h.now >= 10.24:
                h.inbox.append(b"V2")
                h.on_read = None

        h.on_read = switch
        h.run((0.1, b"V1"), (0.85, b""))
        self.assertFalse(h.packets(b"J1"))
        self.assertGreater(h.packets(b"J2")[0][0], 10.4)

    def test_encoder_delay_or_memory_pressure_drops_frame(self):
        for memory in (False, True):
            h = Harness()

            def fail():
                h.on_encode = None
                if memory:
                    raise MemoryError
                h.now += 0.75

            h.on_encode = fail
            h.run((0.06, b"V9"), (1.2, b"v"), (1.8, b""))
            self.assertEqual(len(h.compressions), 2)
            self.assertEqual(len(h.packets(b"J9")), 1)
            self.assertTrue(any(at > 11.4 for at in h.detector))

    def test_bounded_packets_and_overload(self):
        h = Harness()
        h.pressure = True
        h.run((0.03, b"V0", b"P0"), (3.5, b"v", b"p"), (4.0, b""))
        self.assertEqual(h.sent, [(10.0, b"ready")])
        self.assertGreaterEqual(len(h.compressions), 6)
        self.assertGreater(h.detector[-1], 13.8)
        for code in (errno.EMSGSIZE, errno.ENOBUFS, errno.ENOMEM):
            link = NS(send=Mock(side_effect=OSError(code, "full")))
            sensor._video_packet(link, b"V8", 42.0, h.jpeg)
            self.assertEqual(link.send.call_count, 1)

    def test_oversize_reduces_quality_not_resolution(self):
        h = Harness()
        large = b"\xff\xd8" + bytes(sensor.VIDEO_LIMIT) + b"\xff\xd9"
        outputs = iter([large, large, h.jpeg])
        quality = []

        def encode(q):
            quality.append(q)
            return NS(to_bytes=lambda: next(outputs))

        frame = Frame(width=lambda: 640, height=lambda: 480, to_jpeg=encode)
        self.assertEqual(sensor._jpeg(frame), h.jpeg)
        self.assertEqual(quality, [80, 58, 36])
        outputs = iter([large] * 3)
        self.assertIsNone(sensor._jpeg(frame))
        frame.width = lambda: 320
        self.assertIsNone(sensor._jpeg(frame))

    def test_no_stale_hand_face_or_object_after_chat(self):
        engine = sensor.Engine.__new__(sensor.Engine)
        engine.clock = lambda: 100.0
        engine.hand = Mock()
        engine.face = Mock()
        engine.gesture = engine.hand_status = "wave"
        engine.notified = {"cup"}
        engine.previous_face = True
        engine.previous_objects = {"cup", "book"}
        engine.reset_observations()
        self.assertFalse(engine.previous_objects or engine.previous_face or engine.notified)
        self.assertFalse(engine.gesture or engine.hand_status)
        engine.hand._reset.assert_called_once()
        engine.face._reset.assert_called_once()

    @unittest.skipUnless(sys.platform == "linux", "Requires an AF_UNIX seqpacket socket")
    def test_real_seqpacket_channel_no_camera(self):
        owner, worker = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with owner, worker:
            h = Harness()
            owner.send(b"VX")
            frames = 0

            def during_read():
                nonlocal frames
                frames += 1
                if frames == 6:
                    owner.send(b"v")
                if frames == 12:
                    owner.shutdown(socket.SHUT_WR)

            h.engine.interval = 0.005
            h.on_read = during_read
            sensor.serve(worker, h.engine, h)
            owner.settimeout(0.3)
            self.assertEqual(owner.recv(32), b"ready")
            self.assertEqual(owner.recv(131083)[10:], h.jpeg)
            self.assertEqual(len(h.compressions), 1)
            self.assertTrue(h.detector)


if __name__ == "__main__":
    unittest.main()
