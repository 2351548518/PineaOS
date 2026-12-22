"""Synthetic short packets, preview and JPEG multiplexing. No sensor needed."""

from pathlib import Path
import struct
import sys
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from buddy_io import Camera, VIDEO_MAX


class Channel:
    def __init__(self):
        self.messages = []
        self.buffers = []
        self.send = Mock()

    def recv_into(self, dst):
        self.buffers.append(id(dst.obj))
        if not self.messages:
            raise BlockingIOError
        data = self.messages.pop(0)[: len(dst)]
        dst[: len(data)] = data
        return len(data)

    def recv(self, n):
        assert n == 32
        raise BlockingIOError


def camera():
    c = Camera.__new__(Camera)
    c.sock = Channel()
    c.ready, c.timeout = True, 10
    c.proc = Mock()
    c.proc.poll.return_value = None
    return c


def test_only_active_preview_holds_reusable_buffer():
    c = camera()
    c.poll(0.1)
    assert c._scratch is None
    assert c.set_preview(True)
    pixels = b"x" * (192 * 144 * 3)
    c.sock.messages[:] = [c.preview_token + pixels, b"Hpalm", b"palm"]
    assert c.poll(0.2) == "palm" and c.hand == "palm"
    snap = c.preview
    for _ in range(35):
        c.poll(0.3)
    c.sock.messages[:] = [
        c.preview_token + pixels + b"oversize",
        c.preview_token + b"y" * len(pixels),
    ]
    c.poll(0.4)
    assert type(snap) is bytes and snap == pixels
    assert c.preview_id == 2 and c.preview[:1] == b"y"
    assert len(set(c.sock.buffers)) == 1 and len(c._scratch) == len(pixels) + 3
    assert c.set_preview(False)
    assert c._scratch is None and c.preview is None


def test_jpeg_survives_later_preview_and_oversize_rejection():
    c = camera()
    assert c.set_preview(True) and c.set_video(True, 0.1)
    stamp = struct.pack("!d", 0.2)
    jpeg = b"\xff\xd8" + b"X" * (VIDEO_MAX - 4) + b"\xff\xd9"
    data = c.video_token + stamp + jpeg
    frame = c.preview_token + b"y" * (192 * 144 * 3)
    c.sock.messages[:] = [data, frame, b"H", b"alive"]
    c.poll(0.3)
    assert len(c._scratch) == VIDEO_MAX + 11
    packet = c.take_video()
    assert type(packet) is bytes and packet == b"J" + stamp + jpeg
    assert c.preview == frame[2:] and len(set(c.sock.buffers)) == 1
    c.sock.messages[:] = [c.video_token + struct.pack("!d", 0.4) + jpeg + b"oversize"]
    c.poll(0.5)
    assert c.take_video() is None
    assert c.set_video(False, 0.6) and c._scratch is None
    c.poll(0.7)
    assert len(c._scratch) == 192 * 144 * 3 + 3
    assert c.set_preview(False) and c._scratch is None
