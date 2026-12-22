"""Pinea video worker. Config travels on a private socket, never argv or stdout."""

import os
from pathlib import Path
import socket
import sys
import time

MODE = "webrtc_stream"
SIZES = ((640, 480), (1280, 720), (1920, 1080), (2560, 1440))
RATES = (1, 2, 4, 8, 16, 32, 64)
CAPACITY = 384 * 288 * 3


def _parse(url):
    import re
    from urllib.parse import urlsplit

    if (
        not isinstance(url, str)
        or len(url) > 1536
        or not url.startswith("rtmp://")
        or not url.isascii()
    ):
        raise ValueError()
    if any(not 33 <= ord(c) <= 126 for c in url) or "\\" in url:
        raise ValueError()
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.\-]{0,252}", host)
        or parsed.username is not None
        or parsed.fragment
        or parsed.port == 0
    ):
        raise ValueError()
    base, stream = parsed.path[1:].split("/", 1)
    if not re.fullmatch(r"[a-zA-Z0-9_.\-]{1,120}", base) or not stream or stream.startswith("/"):
        raise ValueError()
    if parsed.query:
        stream += "?" + parsed.query
    return host, parsed.port or 1935, base, stream


def _config(value):
    size, rate, codec, rc, mic = map(int, value.split())
    if not 0 <= size < len(SIZES) or not 0 <= rate < len(RATES):
        raise ValueError()
    if any(k not in (0, 1) for k in (codec, rc, mic)):
        raise ValueError()
    if MODE == "webrtc_stream":
        if mic or size == 0:
            raise ValueError()
    elif codec or rc:
        raise ValueError()
    return size, rate, codec, rc, mic


def _ok(rc):
    if rc is not None and int(rc) != 0:
        raise OSError()


class Engine:
    def __init__(self):
        self.source = self.mic = self.preview = self.server = None
        self.width, self.height = 320, 240

    def start(self, config, target):
        from pinea_hal import device

        wants_mic = config != "scan" and _config(config)[-1]
        self._lease = (
            device.acquire("camera", "microphone") if wants_mic else device.acquire("camera")
        )
        try:
            return self._start(config, target)
        except BaseException:
            self.close()
            raise

    def _start(self, config, target):
        from maix import camera, image

        if config == "scan":
            if MODE != "rtmp_live":
                raise ValueError()
            self.preview = camera.Camera(320, 240, image.Format.FMT_RGB888)
            return []
        size, rate, codec, rc, mic = _config(config)
        w, h = SIZES[size]
        self.source = camera.Camera(w, h, image.Format.FMT_YVU420SP, fps=30)
        sw, sh = self.source.get_sensor_size()
        if w > sw or h > sh:
            raise ValueError()
        self.width, self.height = 384, 216 if size else 288
        self.preview = self.source.add_channel(self.width, self.height, image.Format.FMT_RGB888)
        if mic:
            from maix import audio

            self.mic = audio.Recorder()
        bps = RATES[rate] * 1000000
        if MODE == "webrtc_stream":
            from maix import webrtc

            fmt = webrtc.WebRTCStreamType
            quality = webrtc.WebRTCRCType
            self.server = webrtc.WebRTC(
                stream_type=fmt.WEBRTC_STREAM_H265 if codec else fmt.WEBRTC_STREAM_H264,
                rc_type=quality.WEBRTC_RC_VBR if rc else quality.WEBRTC_RC_CBR,
                bitrate=bps,
                gop=15,
                stun_server="",
            )
        elif MODE == "rtsp_stream":
            from maix import rtsp

            self.server = rtsp.Rtsp(bitrate=bps)
        elif MODE == "rtmp_live":
            from maix import rtmp

            self.server = rtmp.Rtmp(*_parse(target), bps)
        else:
            raise ValueError()
        _ok(self.server.bind_camera(self.source))
        if self.mic is not None:
            _ok(self.server.bind_audio_recorder(self.mic))
        _ok(self.server.start())
        if MODE == "rtmp_live":
            return []
        result = []
        from urllib.parse import urlsplit

        for u in self.server.get_urls():
            if len(u) > 175 or not u.isascii() or not u.isprintable():
                continue
            parsed = urlsplit(u)
            if (
                parsed.scheme not in ("rtsp", "http", "https")
                or not parsed.hostname
                or parsed.username is not None
            ):
                continue
            result.append(u)
        return result[:8]

    def close(self):
        # The SDK owns raw references to camera and audio until server release.
        client, self.server = self.server, None
        if client is not None:
            try:
                client.stop()
            except Exception:
                pass
            del client
        for attr in ("mic", "preview", "source"):
            obj = getattr(self, attr)
            setattr(self, attr, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                del obj
        lease, self._lease = getattr(self, "_lease", None), None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)


def _worker(fd, mem, parent):
    import ctypes, resource, signal, mmap, json, select

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        return
    os.set_inheritable(fd, False)
    os.set_inheritable(mem, False)
    with socket.socket(fileno=fd) as ctrl, mmap.mmap(mem, CAPACITY) as buf:
        os.close(mem)
        # Python -I does not inherit the parent app's module search path.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))
        engine = Engine()
        try:
            config, target = json.loads(ctrl.recv(4096))
            from maix import comm, key

            comm.rm_default_comm_listener()
            key.rm_default_listener()
            urls = engine.start(config, target)
            ctrl.send(json.dumps(["scan" if config == "scan" else "running", *urls]).encode())
            pending = False
            due = 0.0
            last = time.monotonic()
            since = last
            while True:
                now = time.monotonic()
                if select.select([ctrl], [], [], max(0, min(0.2, due - now)))[0]:
                    if ctrl.recv(16) != b"ack":
                        break
                    pending = False
                if time.monotonic() < due:
                    continue
                due = time.monotonic() + 0.13
                if (
                    MODE == 'rtmp_live'
                    and config != 'scan'
                    and now - since > 4
                    and not engine.server.is_started()
                ):
                    raise OSError()
                pic = engine.preview.read(block_ms=350)
                if pic is None:
                    if time.monotonic() - last > 3:
                        raise TimeoutError()
                    continue
                last = time.monotonic()
                if config == "scan":
                    codes = pic.find_qrcodes()
                    if codes:
                        key = codes[0].payload()
                        try:
                            _parse(key)
                        except Exception:
                            ctrl.send(b'["invalid"]')
                            return
                        ctrl.send(json.dumps(["target", key]).encode())
                        return
                if not pending:
                    raw = pic.to_bytes()
                    if len(raw) != engine.width * engine.height * 3:
                        raise RuntimeError()
                    buf[: len(raw)] = raw
                    ctrl.send(json.dumps(["preview", engine.width, engine.height]).encode())
                    pending = True
                del pic
        except Exception:
            try:
                ctrl.send(b'["error"]')
            except OSError:
                pass
        finally:
            engine.close()


class StreamAdapter:
    def __init__(self):
        self.ctrl = self.child = self.buf = self.frame = None
        self._target = ""
        self.deadline = 0

    def _launch(self, config):
        import subprocess, json, mmap

        self._stop()
        if config == "scan":
            self._target = ""
            if MODE != "rtmp_live":
                raise ValueError()
        else:
            _config(config)
            if MODE == "rtmp_live":
                _parse(self._target)
        self.ctrl, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with other:
            fd = os.memfd_create("pinea-preview")
            try:
                os.ftruncate(fd, CAPACITY)
                self.buf = mmap.mmap(fd, CAPACITY, access=mmap.ACCESS_READ)
                self.child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        str(Path(__file__).resolve()),
                        "--worker",
                        str(other.fileno()),
                        str(fd),
                        str(os.getpid()),
                    ],
                    pass_fds=(other.fileno(), fd),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            finally:
                os.close(fd)
        self.ctrl.send(json.dumps([config, self._target]).encode())
        self.ctrl.setblocking(False)
        self.deadline = time.monotonic() + (30 if config == "scan" else 16)
        self.scanning = config == "scan"
        return "stream", "loading"

    def request(self, key, value):
        if key != "stream":
            return
        if value == "stop":
            self.close()
            return "stream", "off"
        if self.child is not None:
            return
        try:
            return self._launch(value)
        except Exception:
            self.close()
            return "stream", "error"

    def read(self):
        if self.ctrl is None:
            return
        if time.monotonic() >= self.deadline:
            self.close()
            return "stream", "timeout"
        try:
            import json

            try:
                raw = self.ctrl.recv(4096)
            except BlockingIOError:
                return
            if not raw:
                raise OSError()
            status, *args = json.loads(raw)
            if status == "preview":
                w, h = args
                if (w, h) not in ((320, 240), (384, 216), (384, 288)):
                    raise ValueError()
                self.frame = (w, h, self.buf[: w * h * 3])
                try:
                    self.ctrl.send(b"ack")
                except (BrokenPipeError, ConnectionResetError):
                    pass
                if not self.scanning:
                    self.deadline = time.monotonic() + 6
                return "preview", ""
            if status == "target" and self.scanning:
                host, port, _, _ = _parse(args[0])
                self._stop()
                self._target = args[0]
                return "stream", f"target\n{host}:{port}"
            if status == "invalid":
                self.close()
                return "stream", "invalid"
            if status == "scan":
                return "stream", "scan"
            if status == "running":
                self.deadline = time.monotonic() + 6
                return "stream", "\n".join(["running", *args])
            raise OSError()
        except Exception:
            self.close()
            return "stream", "error"

    def media(self, key, w, h, zoom=False):
        if key == "@stream" and self.frame and self.frame[:2] == (w, h):
            return self.frame

    def _stop(self):
        if self.ctrl:
            try:
                self.ctrl.send(b"stop")
            except OSError:
                pass
            self.ctrl.close()
            self.ctrl = None
        if self.child:
            import subprocess

            try:
                self.child.wait(timeout=1.4)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait(timeout=1)
            self.child = None
        if self.buf:
            self.buf.close()
            self.buf = None
        self.frame = None

    def close(self):
        self._target = ""
        self._stop()


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == "--worker":
    _worker(*map(int, sys.argv[2:]))
