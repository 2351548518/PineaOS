"""No-device tests for the viewfinder, stale-frame handling and consent."""

import base64
import contextlib
import io
import socket
import sys
from types import SimpleNamespace

import pytest

import bridge54 as bridge


class Wire:
    def __init__(self, commands):
        self.commands = io.BytesIO(commands)
        self.sent = []
        self.active = False

    def recv(self, n):
        return self.commands.read(min(1, n))  # deliberately fragmented frame IDs

    def sendall(self, data):
        if len(data) == 5 and bytes(data[:1]) == b"J":
            assert not self.active
        self.sent.append(bytes(data))

    def settimeout(self, _):
        pass

    def setsockopt(self, *_):
        pass


class Sensor:
    """One reusable DMA buffer. Retaining an old SDK view would be incorrect."""

    fmt = "rgb"

    def __init__(self):
        self.n = 0
        self.buffer = bytearray(4 * bridge.RGB_SIZE)
        self.closed = False

    def read(self, block_ms):
        self.n += 1
        self.buffer[:] = bytes([self.n]) * len(self.buffer)
        return self

    def width(self):
        return 640

    def height(self):
        return 480

    def format(self):
        return self.fmt

    def to_bytes(self, copy):
        assert not copy
        return self.buffer

    def close(self):
        self.closed = True


class Images:
    Format = SimpleNamespace(FMT_RGB888=Sensor.fmt)

    def __init__(self):
        self.converted = []

    def from_bytes(self, w, h, fmt, raw, copy):
        assert (w, h, fmt, copy) == (640, 480, Sensor.fmt, False)
        self.converted.append(raw[0])
        return SimpleNamespace(
            to_jpeg=lambda q: SimpleNamespace(
                to_bytes=lambda: b"\xff\xd8\xff" + bytes([raw[0]]) + b"\xff\xd9"
            )
        )


class Downscale:
    def __init__(self, slot):
        self.slot = slot

    def write(self, img, mirror):
        assert not mirror
        self.slot[:] = bytes([img.n]) * len(self.slot)


def run(wire, sensor, image):
    slot = bytearray(bridge.RGB_SIZE)
    return bridge._preview_loop(wire, sensor, image, Downscale(slot), slot, warm=0)


def test_preview_does_not_encode_before_shutter():
    cam, images = Sensor(), Images()
    wire = Wire(b"N")
    assert run(wire, cam, images) is None
    assert cam.n == 2 and not images.converted
    assert wire.sent[0] == bridge.HEADER.pack(b"F", 1)
    assert wire.sent[2] == bridge.HEADER.pack(b"F", 2)
    assert wire.sent[1][0] == 1 and wire.sent[3][0] == 2


def test_shutter_uses_frame_on_screen_during_inflight_request():
    for index in (1, 2):
        cam, images = Sensor(), Images()
        data = run(Wire(b"N" + bridge.HEADER.pack(b"P", index)), cam, images)
        assert cam.n == 2 and images.converted == [index]
        assert base64.b64decode(data)[3] == index


@pytest.mark.parametrize("index", [0, 1, 4])
def test_stale_preview_does_not_fall_back_to_another_frame(index):
    cam, images = Sensor(), Images()
    with pytest.raises(ValueError, match="expired"):
        run(Wire(b"NN" + bridge.HEADER.pack(b"P", index)), cam, images)
    assert not images.converted


@pytest.mark.parametrize("cmd", [b"", b"N", b"N" + bridge.HEADER.pack(b"P", 1), b"NP\x00"])
def test_release_before_result_and_on_cancel_or_partial_request(cmd, monkeypatch):
    wire, cam, images = Wire(cmd), Sensor(), Images()

    @contextlib.contextmanager
    def media():
        wire.active = True
        try:
            yield
        finally:
            wire.active = False

    monkeypatch.delenv("GO54_NO_CAPTURE", raising=False)
    monkeypatch.setitem(sys.modules, "live", SimpleNamespace(resources=media))
    monkeypatch.setitem(sys.modules, "pet_local", SimpleNamespace(Preview=Downscale))
    monkeypatch.setitem(
        sys.modules,
        "maix",
        SimpleNamespace(
            image=images,
            camera=SimpleNamespace(Camera=lambda *_a, **_k: cam),
            key=SimpleNamespace(rm_default_listener=lambda: None),
            comm=SimpleNamespace(rm_default_comm_listener=lambda: None),
        ),
    )
    loop = bridge._preview_loop
    monkeypatch.setattr(bridge, "_preview_loop", lambda *a: loop(*a, warm=0))
    with contextlib.suppress(EOFError):
        bridge.viewfinder(wire)
    assert not wire.active and cam.closed == bool(cmd)
    assert bool(images.converted) == (len(cmd) == 6)
    if images.converted:
        assert wire.sent[-2] == bridge.HEADER.pack(b"J", len(wire.sent[-1]))


def test_no_capture_flag_prevents_media_acquisition(monkeypatch):
    monkeypatch.setenv("GO54_NO_CAPTURE", "1")
    with pytest.raises(PermissionError):
        bridge.viewfinder(Wire(b"N"))


def test_leaving_before_worker_start_does_not_open_camera(monkeypatch):
    monkeypatch.delenv("GO54_NO_CAPTURE", raising=False)
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"N")
        left.close()
        with pytest.raises(EOFError):
            bridge.viewfinder(right)


def test_old_capture_route_removed_and_only_explicit_send_queues_image():
    calls = []

    def api(route, **params):
        if route == "timeline":
            return dict(session=dict(id="14"))
        calls.append((route, params))

    req = dict(sid="14", arg="", text="这是什么", confirmed=True, photo="/9j/Af/Z")
    with pytest.raises(ValueError):
        bridge.handle(dict(req, op="photo.fast"), api)
    with pytest.raises(ValueError):
        bridge.handle(dict(req, op="send.fast", confirmed=False), api)
    assert not calls
    assert bridge.handle(dict(req, op="send.fast"), api) == dict(home=True)
    assert calls == [
        (
            "tasks",
            dict(
                op="add",
                kind="chat",
                text="这是什么",
                model="MiniCPM-V-4.7-1B",
                image=req["photo"],
                _sid="14",
                verify="no",
            ),
        )
    ]
