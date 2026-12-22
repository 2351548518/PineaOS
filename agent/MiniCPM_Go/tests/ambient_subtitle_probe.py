"""Explicit, paid subtitle QA. Only synthetic images, TTS and a silent sink.

No camera, microphone, output device, transcripts or raw responses in the logs.
Requires the adjacent v35 synthetic fixture. Importing this module never calls MAP.
"""

import argparse
import asyncio
import os
from pathlib import Path
import signal
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ambient_video_probe import Synthetic, rss


class CaptionProbe(Synthetic):
    def __init__(self, rate, pcm, channel, seconds):
        super().__init__(rate, pcm, channel, seconds)
        self.ask = [0, seconds // 2]
        self.pet = [0, 0]
        self.matched = [False, False]
        self.user = self.clear = self.listen_total = self.transcripts = 0
        self.input_events = self.input_text = 0
        self.text_ms = [None, None]
        self.audio_ms = [None, None]
        self.caption_ms = [None, None]

    def notify(self, status):
        if not self.start and status == "listening":
            self.start = time.monotonic()

    def stamp(self, times):
        if self.index >= 0 and times[self.index] is None:
            times[self.index] = round((time.monotonic() - self.start) * 1000)

    def observe(self, kind, packet):
        super().observe(kind, packet)
        if kind != "event":
            return
        tag, variant = packet["type"], packet.get("kind")
        listen = tag == "response.listen" or (
            tag == "response.output.delta" and variant == "listen"
        )
        if listen:
            self.listen_total += 1
            transcript = packet.get("transcript")
            self.transcripts += int(isinstance(transcript, str) and bool(transcript.strip()))
        elif tag == "response.output_text.delta" or (
            tag == "response.output.delta" and variant == "text"
        ):
            text = packet.get("text") or packet.get("delta") or packet.get("data")
            if isinstance(text, str) and text.strip():
                self.stamp(self.text_ms)
        elif tag.startswith(
            (
                "conversation.item.input_audio_transcription.",
                "input_audio_transcription.",
                "response.input_audio_transcription.",
                "response.input_text.",
            )
        ):
            self.input_events += 1
            text = packet.get("transcript") or packet.get("text") or packet.get("delta")
            self.input_text += int(isinstance(text, str) and bool(text.strip()))

    async def write(self, pcm):
        await super().write(pcm)
        if self.index >= 0 and self.answers[self.index]:
            self.stamp(self.audio_ms)

    def accept(self, packet):
        if packet == b"C":
            self.clear += 1
            return
        if not 2 <= len(packet) <= 641 or packet[:1] not in (b"P", b"U"):
            raise ValueError()
        text = packet[1:].decode("utf-8")
        if len(text) > 160 or not text.strip() or any(c in text for c in "\n\r\x00"):
            raise ValueError()
        if packet[:1] == b"U":
            self.user += 1
        elif self.index >= 0:
            self.stamp(self.caption_ms)
            self.pet[self.index] += 1
            if ("蓝", "红")[self.index] in text:
                self.matched[self.index] = True

    async def captions(self):
        loop = asyncio.get_running_loop()
        while True:
            # Both endpoints carry one complete record per send. The sibling
            # feed task only sends JPEGs and never consumes a caption here.
            self.accept(await loop.sock_recv(self.channel, 642))

    def report(self):
        print(
            "O5 seconds",
            self.elapsed(),
            "closed",
            self.closed,
            "units",
            self.units,
            "nonquiet audio bytes",
            self.answers,
            "model color hits",
            self.colors,
            flush=True,
        )
        print(
            "pet snapshots",
            self.pet,
            "caption color hits",
            self.matched,
            "clears",
            self.clear,
            "user snapshots",
            self.user,
            "listen events",
            self.listen_total,
            "nonempty listen transcripts",
            self.transcripts,
            "input transcript events",
            self.input_events,
            "nonempty input events",
            self.input_text,
            flush=True,
        )
        delta = [
            None if c is None or a is None else c - a
            for c, a in zip(self.caption_ms, self.audio_ms)
        ]
        print(
            "first text ms",
            self.text_ms,
            "first caption ms",
            self.caption_ms,
            "first nonquiet audio ms",
            self.audio_ms,
            "caption minus audio ms",
            delta,
            flush=True,
        )


async def test(app, seconds):
    sys.path.insert(0, str(app))
    import ambient_voice as voice

    if Path(voice.__file__).resolve() != app / "ambient_voice.py" or voice.LIVE_SECONDS != 300:
        raise ValueError()
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with left, right:
        left.setblocking(False)
        rate, pcm = voice.synthesize(4, "请说出圆形的颜色，蓝色就挥挥手，红色就给个抱抱。")
        print("VoxCPM2 Hz", rate, "ms", round(len(pcm) * 500 / rate), "KiB", rss(), flush=True)
        device = CaptionProbe(rate, pcm, left, seconds)
        try:
            await voice.race(
                device.feed(),
                device.captions(),
                voice.from_socket(
                    5,
                    device.notify,
                    right,
                    device=lambda: device,
                    seconds=seconds,
                    observe=device.observe,
                ),
            )
            # race cancels the receiver when the full-duplex session ends.
            while True:
                try:
                    device.accept(left.recv(642))
                except BlockingIOError:
                    break
        finally:
            device.report()
        if (
            not device.closed
            or device.elapsed() < seconds - 0.5
            or device.units < seconds - 2
            or min(device.answers) < 1000
            or not all(device.pet)
            or not device.listen_total
            or not all(device.colors)
            or not all(device.matched)
        ):
            raise ValueError()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--synthetic-map", action="store_true", required=True)
    parser.add_argument("--seconds", type=int, default=25)
    args = parser.parse_args()
    if (
        sys.platform != "linux"
        or os.geteuid() == 0
        or Path.cwd() != Path("/var/lib/minicpm-go")
        or not 24 <= args.seconds <= 26
    ):
        raise SystemExit(2)
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(args.seconds + 75)
    app = HERE.parent / "app" if args.staged else Path("/opt/pineacam/minicpm-go/app")
    try:
        asyncio.run(test(app, args.seconds))
    except Exception as error:
        print("FAILED", type(error).__name__, flush=True)
        raise SystemExit(1)
