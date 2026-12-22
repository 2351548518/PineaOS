"""Paid O5 probe. Generated circles, one synthetic question and a silent sink.

Run explicitly as minicpm-go from /var/lib/minicpm-go. No camera, audio device,
personal data, model response or recording is used as a source or logged.
"""

import argparse
import asyncio
import base64
import io
import os
from pathlib import Path
import signal
import socket
import struct
import sys
import time


def circle(color):
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (640, 480), "white")
    ImageDraw.Draw(picture).ellipse((120, 40, 520, 440), fill=color)
    output = io.BytesIO()
    picture.save(output, "JPEG")
    return output.getvalue()


def rss():
    # Self only. kB is the kernel's KiB label.
    return {
        row.split(":")[0]: int(row.split()[1])
        for row in Path("/proc/self/status").read_text().splitlines()
        if row.startswith(("VmRSS:", "VmHWM:"))
    }


class Synthetic:
    def __init__(self, rate, pcm, channel, seconds):
        import numpy as np

        raw = np.frombuffer(pcm, "<i2")
        self.data = (
            np.interp(np.arange(0, len(raw), rate / 16000), np.arange(len(raw)), raw)
            .astype("<i2")
            .tobytes()
        )
        self.channel = channel
        self.seconds = seconds
        self.images = (circle("blue"), circle("red"))
        last = seconds - min(18, seconds // 2)
        self.ask = [0] + list(range(58, last - 24, 60)) + [last]
        self.index = -1
        self.answers = [0] * len(self.ask)
        self.colors = [False] * len(self.ask)
        self.poses = []
        self.start = self.stopped = self.last = self.max_gap = 0.0
        self.chunks = self.forced = self.listens = self.units = self.cut = 0
        self.buckets = [0] * ((seconds + 59) // 60)
        self.closed = False
        self.reason = None

    def elapsed(self):
        return round((self.stopped or time.monotonic()) - self.start, 2) if self.start else 0.0

    def notify(self, status):
        if not self.start and status == "listening":
            self.start = time.monotonic()
        if status.startswith("pose:"):
            self.poses.append((self.elapsed(), status[5:]))
        print("state", self.elapsed(), status, flush=True)

    async def feed(self):
        while True:
            image = self.images[max(self.index, 0) % 2]
            self.channel.send(b"J" + struct.pack("!d", time.monotonic()) + image)
            await asyncio.sleep(0.5)

    async def read(self):
        # Clock against an absolute 100 ms deadline to avoid accumulating
        # Python scheduling drift across 3,000 simulated hardware periods.
        await asyncio.sleep(max(0.0, self.start + (self.chunks + 1) * 0.1 - time.monotonic()))
        if self.index + 1 < len(self.ask) and self.chunks == self.ask[self.index + 1] * 10:
            self.index += 1
            self.offset = -6400
            print("question", self.index + 1, self.elapsed(), flush=True)
        self.chunks += 1
        start = self.offset
        self.offset += 3200
        return bytes(3200) if start < 0 else self.data[start : start + 3200].ljust(3200, b"\0")

    def observe(self, kind, packet):
        if kind == "unit":
            now = time.monotonic()
            if self.last:
                self.max_gap = max(self.max_gap, now - self.last)
            self.last = now
            if len(base64.b64decode(packet["audio"], validate=True)) != 64000:
                raise ValueError()
            (encoded,) = packet["video_frames"]
            if base64.b64decode(encoded, validate=True) != self.images[self.index % 2]:
                raise ValueError()
            self.units += 1
            self.buckets[min((self.chunks - 1) // 600, len(self.buckets) - 1)] += 1
            self.forced += int(bool(packet.get("force_listen")))
            if self.units % 30 == 0:
                print(
                    "sample",
                    self.elapsed(),
                    "units",
                    self.units,
                    "bins",
                    self.buckets,
                    "KiB",
                    rss(),
                    flush=True,
                )
            return
        tag = packet["type"]
        if tag == "session.closed":
            reason = packet.get("reason")
            self.reason = (
                reason
                if reason
                in (
                    "timeout",
                    "client_closed",
                    "input_mode_error",
                    "model_protocol_error",
                    "backend_error",
                    "worker_removed",
                )
                else "server_closed"
            )
        if packet.get("kind") == "listen":
            self.listens += 1
        if self.index >= 0 and (
            packet.get("kind") == "text" or tag == "response.output_text.delta"
        ):
            text = packet.get("text") or packet.get("delta") or packet.get("data")
            if isinstance(text, str) and ("蓝", "红")[self.index % 2] in text:
                self.colors[self.index] = True

    async def write(self, pcm):
        import numpy as np

        if self.index >= 0 and np.max(np.abs(np.frombuffer(pcm, "<i2").astype("i4"))) > 10:
            self.answers[self.index] += len(pcm)

    def silence(self):
        self.cut += 1

    def close(self):
        self.stopped = time.monotonic()
        self.closed = True

    def report(self):
        print(
            "O5 seconds",
            self.elapsed(),
            "requested",
            self.seconds,
            "reason",
            self.reason,
            "closed",
            self.closed,
            "valid units",
            self.units,
            "bins",
            self.buckets,
            "max gap s",
            round(self.max_gap, 3),
            "answers B",
            self.answers,
            "colors",
            self.colors,
            "tail color",
            self.colors[-1],
            "listen",
            self.listens,
            "cut",
            self.cut,
            "forced",
            self.forced,
            "poses",
            self.poses[:30],
            "KiB",
            rss(),
            flush=True,
        )


async def test(app, seconds):
    sys.path.insert(0, str(app))
    import ambient_voice as voice

    if Path(voice.__file__).resolve() != app / "ambient_voice.py" or voice.LIVE_SECONDS != 300:
        raise ValueError()
    rate, pcm = voice.synthesize(4, "请说出圆形的颜色，蓝色就挥挥手，红色就给个抱抱。")
    print("VoxCPM2 Hz", rate, "ms", round(len(pcm) * 500 / rate), "KiB", rss(), flush=True)
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with left, right:
        left.setblocking(False)
        device = Synthetic(rate, pcm, left, seconds)
        try:
            await voice.race(
                device.feed(),
                voice.from_socket(
                    5,
                    device.notify,
                    right,
                    device=lambda: device,
                    seconds=seconds,
                    observe=device.observe,
                ),
            )
            if not device.reason:
                device.reason = (
                    "local_limit" if device.elapsed() >= seconds - 0.1 else "server_closed"
                )
        except Exception as exc:
            device.reason = device.reason or type(exc).__name__
            raise
        finally:
            device.report()
        if (
            device.units < seconds - 2
            or not device.closed
            or device.elapsed() < seconds - 0.5
            or min(device.answers[0], device.answers[-1]) < 1000
            or not device.poses
            or not device.listens
            or not device.colors[-1]
        ):
            raise ValueError()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--synthetic-map", action="store_true", required=True)
    parser.add_argument("--seconds", type=int, default=26)
    args = parser.parse_args()
    if (
        sys.platform != "linux"
        or os.geteuid() == 0
        or Path.cwd() != Path("/var/lib/minicpm-go")
        or not 24 <= args.seconds <= 300
    ):
        raise SystemExit(2)
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(args.seconds + 75)
    app = (
        Path(__file__).resolve().parents[1] / "app"
        if args.staged
        else Path("/opt/pineacam/minicpm-go/app")
    )
    try:
        asyncio.run(test(app, args.seconds))
    except Exception as error:
        print("FAILED", type(error).__name__, flush=True)
        raise SystemExit(1)
