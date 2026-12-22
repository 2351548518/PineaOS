"""Explicit, paid MAP smoke test using only synthetic samples held in memory.

Run as minicpm-go from its private data directory with -IBu. No ALSA group,
camera, microphone or speaker is needed. Do not include in automatic discovery.
"""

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

APP = (
    Path(__file__).resolve().parents[1] / "app"
    if "--staged" in sys.argv
    else Path("/opt/pineacam/minicpm-go/app")
)
sys.path.insert(0, str(APP))


def circle(color):
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (640, 480), "white")
    ImageDraw.Draw(picture).ellipse((120, 40, 520, 440), fill=color)
    output = io.BytesIO()
    picture.save(output, "JPEG")
    return output.getvalue()


class Synthetic:
    """One question, two pictures. Never use any device, profile or file input."""

    def __init__(self, rate, pcm, channel):
        import numpy as np

        raw = np.frombuffer(pcm, "<i2")
        self.data = (
            np.interp(np.arange(0, len(raw), rate / 16000), np.arange(len(raw)), raw)
            .astype("<i2")
            .tobytes()
        )
        self.pos = -6400
        self.channel = channel
        self.images = [circle("blue"), circle("red")]
        self.cut = self.forced = self.listens = self.units = self.frames = 0
        self.seen = [False, False]
        self.peak = [0, 0]
        self.received = [0, 0]
        self.last = self.first_audio = self.max_gap = 0.0
        self.closed = self.sent_cut = False
        self.questions = 0
        self.replayed = False
        self.types = set()

    async def feed(self):
        while True:
            frame = self.images[int(self.sent_cut)]
            self.channel.send(b"J" + struct.pack("!d", time.monotonic()) + frame)
            await asyncio.sleep(0.5)

    async def read(self):
        await asyncio.sleep(0.1)
        # Interrupt only after actual speech. Switch to a different picture,
        # then repeat the same question after the forced listening unit.
        if (
            not self.sent_cut
            and self.first_audio
            and self.pos >= len(self.data)
            and (self.seen[0] or time.monotonic() - self.first_audio >= 1.8)
        ):
            self.sent_cut = True
            self.channel.send(b"I")
        if self.pos < 0 or self.sent_cut and not self.replayed:
            self.pos += 3200
            return bytes(3200)
        start = self.pos
        self.pos += 3200
        if start == 0:
            self.questions += 1
        return self.data[start : self.pos].ljust(3200, b"\0")

    def observe(self, kind, packet):
        if kind == "unit":
            now = time.monotonic()
            if self.last:
                self.max_gap = max(self.max_gap, now - self.last)
            self.last = now
            if len(base64.b64decode(packet["audio"], validate=True)) != 64000:
                raise ValueError()
            (raw,) = packet["video_frames"]
            frame = self.images.index(base64.b64decode(raw, validate=True))
            if frame == 1:
                self.frames += 1
            self.units += 1
            if packet.get("force_listen"):
                self.forced += 1
                if self.sent_cut and not self.replayed:
                    self.replayed = True
                    self.pos = -9600
            return
        tag = packet["type"]
        label = packet.get("kind")
        if label == "listen":
            self.listens += 1
        if label == "text" or tag == "response.output_text.delta":
            text = packet.get("text") or packet.get("delta") or packet.get("data") or ""
            i = int(self.replayed)
            if ("蓝", "红")[i] in str(text):
                self.seen[i] = True
        # Schema diagnostics only. Never emit service text, media or credentials.
        if (tag, label) not in self.types and len(self.types) < 10:
            self.types.add((tag, label))
            print("event", tag, label, sorted(packet.keys()), flush=True)

    async def write(self, pcm):
        import numpy as np

        if not self.first_audio:
            self.first_audio = time.monotonic()
        i = int(self.replayed)
        self.received[i] += len(pcm)
        self.peak[i] = max(
            self.peak[i], int(np.max(np.abs(np.frombuffer(pcm, "<i2").astype("i4"))))
        )

    def silence(self):
        self.cut += 1

    def close(self):
        self.closed = True


async def test():
    import ambient_voice as voice

    if Path(voice.__file__).resolve() != APP / "ambient_voice.py":
        raise ValueError()
    rate, pcm = voice.synthesize(4, "请先说出画面中间圆形的颜色，然后慢慢数到十。")
    print("VoxCPM2 Hz", rate, "ms", round(len(pcm) * 500 / rate), flush=True)
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with left, right:
        left.setblocking(False)
        device = Synthetic(rate, pcm, left)
        try:
            await voice.race(
                device.feed(),
                voice.from_socket(
                    5,
                    lambda state: print(state, flush=True),
                    right,
                    device=lambda: device,
                    seconds=24,
                    observe=device.observe,
                ),
            )
        finally:
            print(
                "O5 synthetic units",
                device.units,
                "second picture units",
                device.frames,
                "max spacing s",
                round(device.max_gap, 3),
                "reply bytes",
                device.received,
                "non-silent",
                min(device.peak) > 10,
                "colors matched",
                device.seen,
                "questions",
                device.questions,
                "listen",
                device.listens,
                "interrupts",
                device.cut,
                "force_listen",
                device.forced,
                "closed",
                device.closed,
                flush=True,
            )
        if (
            min(device.received) < 1000
            or min(device.peak) <= 10
            or not device.closed
            or not 0 < device.frames < device.units
            or not all(device.seen)
            or not device.listens
            or device.questions != 2
            or device.forced != 1
            or device.cut != 1
        ):
            raise ValueError()


if __name__ == "__main__":
    if (
        sorted(sys.argv[1:]) not in (["--synthetic-map"], ["--staged", "--synthetic-map"])
        or sys.platform != "linux"
        or os.geteuid() == 0
        or Path.cwd() != Path("/var/lib/minicpm-go")
    ):
        raise SystemExit(2)
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(85)
    try:
        asyncio.run(test())
    except Exception as error:
        print("FAILED", type(error).__name__, flush=True)
        raise SystemExit(1)
