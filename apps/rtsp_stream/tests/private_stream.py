"""Installed Rust + SDK + IPC lifecycle. Only the sensor and media services are synthetic.

No server is started. The test replaces the child invocation entirely, dispatching
the real worker only after a synthetic Maix module is installed. The guard rejects
any attempt to use internet sockets in the test process or the child.
"""

from pathlib import Path
from types import SimpleNamespace as NS
import argparse
import os
import sys
import time
import subprocess
import socket

NAMES = ("rtsp_stream", "rtmp_live", "webrtc_stream")


def require(yes):
    if not yes:
        raise RuntimeError("Synthetic media check failed")


def isolated():
    def audit(event, args):
        if event in ("socket.bind", "socket.connect", "socket.getaddrinfo"):
            raise RuntimeError("Network disabled")
        if event == "socket.__new__" and args[1] in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError("Internet sockets disabled")

    sys.addaudithook(audit)


def worker(path, fd, mem, parent):
    import importlib.util

    spec = importlib.util.spec_from_file_location("stream_adapter", path)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    require(adapter.MODE in NAMES and "maix" not in sys.modules)
    seen = []

    class Video:
        def __init__(self, w, h, *args, **kwargs):
            self.w = w
            self.h = h
            self.data = b"\x11\x66\x77" * (w * h)

        def get_sensor_size(self):
            return (2560, 1440)

        def add_channel(self, w, h, *args):
            return Video(w, h)

        def read(self, block_ms):
            return self

        def to_bytes(self):
            return self.data

        def close(self):
            seen.append("camera")

        def find_qrcodes(self):
            return [NS(payload=lambda: "rtmp://example.test/live/test")]

    class Media:
        def __init__(self, *args, **kwargs):
            pass

        def bind_camera(self, v):
            require(isinstance(v, Video))

        def bind_audio_recorder(self, v):
            require(v is not None)

        def is_started(self):
            return True

        def get_urls(self):
            return ["rtsp://127.0.0.1:8554/live", "http://127.0.0.1:8000/"]

        def start(self):
            seen.append("active")

        def stop(self):
            seen.append("stop")

    sys.modules["maix"] = NS(
        camera=NS(Camera=Video),
        image=NS(Format=NS(FMT_RGB888=1, FMT_YVU420SP=2)),
        audio=NS(Recorder=lambda: NS(close=lambda: seen.append("mic"))),
        comm=NS(rm_default_comm_listener=lambda: None),
        key=NS(rm_default_listener=lambda: None),
        webrtc=NS(
            WebRTC=Media,
            WebRTCStreamType=NS(WEBRTC_STREAM_H264=3, WEBRTC_STREAM_H265=4),
            WebRTCRCType=NS(WEBRTC_RC_CBR=5, WEBRTC_RC_VBR=6),
        ),
        rtsp=NS(Rtsp=Media),
        rtmp=NS(Rtmp=Media),
    )

    # -I worker: no parent-process mock survives exec. Resolve the same
    # pinned SDK module that Engine.start will import, before dispatch.
    root = Path(path).resolve(strict=True).parents[1]
    sdk = root / "sdk"
    sys.path.insert(0, str(sdk))
    from pinea_hal import device

    require(Path(device.__file__).resolve(strict=True) == sdk / "pinea_device.py")
    leases = []
    token = object()

    def hold(*resources):
        require(not leases and resources in (("camera",), ("camera", "microphone")))
        leases.append(resources)
        return token

    def release(source):
        require(source is token and len(leases) == 1)
        leases.append("returned")

    device.acquire = hold
    device.release = release

    adapter._worker(int(fd), int(mem), int(parent))
    want = ("camera", "microphone") if "mic" in seen else ("camera",)
    require(leases == [want, "returned"])
    if seen == ["camera"]:
        require(adapter.MODE == "rtmp_live")
    else:
        require(
            seen
            == ["active", "stop"]
            + ([] if adapter.MODE == "webrtc_stream" else ["mic"])
            + ["camera", "camera"]
        )


def exercise(runtime, name):
    path = runtime.ROOT / name / "stream_adapter.py"
    require(path.is_file() and not path.is_symlink())
    original = subprocess.Popen
    launched = []

    def fixture(cmd, **kwargs):
        require(cmd[:5] == [sys.executable, "-I", "-B", str(path), "--worker"] and len(cmd) == 8)
        proc = original(
            [sys.executable, "-I", "-B", __file__, "--fixture", str(path), *cmd[5:]], **kwargs
        )
        launched.append(proc)
        return proc

    subprocess.Popen = fixture
    try:
        with runtime.Application(name) as ui:
            d = ui.adapter

            def draw():
                status = ui.poll()
                if (
                    status
                    and status[0] == "stream"
                    and status[1] in ("error", "timeout", "invalid")
                ):
                    raise RuntimeError(name + " synthetic worker: " + status[1])
                if ui.dirty:
                    require(len(ui.frame()) == 921600)
                require(not ui.errors)

            def until(done):
                end = time.monotonic() + 6
                while not done():
                    require(time.monotonic() < end)
                    draw()
                    time.sleep(0.014)

            draw()
            require(not launched)
            if name == "rtmp_live":
                ui.event(1, 490, 245)
                until(lambda: d._target)
                require(d.child is None and len(launched) == 1 and launched[0].returncode == 0)
            if name != "webrtc_stream":
                ui.event(1, 125, 245)
            ui.event(1, 500, 417)
            ui.event(1, 500, 417)
            require(d.child is None)
            ui.event(2, 500, 417)
            require(d.child and d.buf and d.ctrl)
            until(lambda: ui.media_count >= 3)
            require(d.frame[2][0:3] == b"\x11\x66\x77")
            if name != "rtmp_live":
                ui.event(1, 521, 51)
                draw()
                ui.event(1, 208, 223)
                draw()
            ui.event(1, 330, 420)
            draw()
            require(
                d.child is None
                and d.buf is None
                and d.frame is None
                and d.ctrl is None
                and not d._target
            )
            require(launched[-1].returncode == 0)
            ui.event(4)
            require(ui.result == "home")
            print(
                "PASS",
                name,
                "Rust + installed worker + anonymous preview + stop, synthetic devices",
                flush=True,
            )
    finally:
        subprocess.Popen = original


if __name__ == "__main__":
    isolated()
    if sys.argv[1:2] == ["--fixture"]:
        worker(*sys.argv[2:])
    else:
        p = argparse.ArgumentParser()
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--synthetic", action="store_true", required=True)
        root = p.parse_args().root.resolve(strict=True)
        sys.path.insert(0, str(root / "sdk"))
        import pinea_runtime

        require(pinea_runtime.ROOT == root)
        for name in NAMES:
            exercise(pinea_runtime, name)
