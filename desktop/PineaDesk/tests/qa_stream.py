"""Explicit synthetic MAP probe. Offline colour frames & TTS. Never opens real media."""

import os, sys, asyncio, socket, resource, time, base64, signal, struct
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from ambient_video_probe import Synthetic


class Probe(Synthetic):
    def __init__(self, *args):
        super().__init__(*args)
        self.ask = [0, 13]
        self.arrivals = []
        self.meter = [0, 0, 0, 0]
        self.events = []
        self.until = 0.0
        self.starved = 0

    def playback(self):
        return max(0, round((self.until - time.monotonic()) * 24000)), self.starved, 220, 0

    async def read(self):
        return await super().read()

    def observe(self, what, p):
        if what == "unit":
            self.units += 1
            self.forced += int(
                bool(p["input"].get("force_listen") if "input" in p else p.get("force_listen"))
            )
        elif what == "event":
            tag = p.get("kind", p.get("type"))
            if tag in ("text", "listen", "audio", "response.done", "response.output_audio.delta"):
                self.events.append((self.elapsed(), tag))
            if tag == "text" and self.index >= 0:
                text = p.get("text") or p.get("data") or p.get("delta") or ""
                if ("蓝", "红")[self.index] in text:
                    self.colors[self.index] = True

    async def write(self, pcm):
        now = time.monotonic()
        if 0 < now - self.until < 0.30:
            self.starved += 1
        self.until = (self.until if self.until >= now else now + 0.22) + len(pcm) / 48000
        self.arrivals.append((self.elapsed(), round(len(pcm) / 48)))
        await super().write(pcm)

    async def drain(self):
        loop = asyncio.get_running_loop()
        while True:
            block = await loop.sock_recv(self.channel, 1024)
            if not block:
                return
            if block[:1] == b"M":
                assert len(block) == 3 and block[1] <= 100
                self.meter[0] += 1
                for i in range(3):
                    self.meter[i + 1] += int(bool(block[2] & (1 << i)))


async def test(mode):
    sys.path.insert(0, str(here if mode == "new" else Path("/opt/pineacam/minicpm-go/app")))
    if str(here) == sys.path[0]:
        sys.path.insert(1, "/opt/pineacam/minicpm-go/app")
    import ambient_voice as voice

    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b:
        a.setblocking(False)
        rate, pcm = voice.synthesize(4, "请先说出圆形的颜色，然后用一句话介绍小松鼠。")
        print("tts ok", rate, len(pcm))
        device = Probe(rate, pcm, a, 26)
        await voice.race(
            device.feed(),
            device.drain(),
            voice.from_socket(
                5, device.notify, b, device=lambda: device, seconds=26, observe=device.observe
            ),
        )
        print(
            "duration/units/forced/cut/estimated_short_gaps",
            device.elapsed(),
            device.units,
            device.forced,
            device.cut,
            device.starved,
        )
        print("audio packet times (s), durations (ms)", device.arrivals)
        print("metadata", device.events[:68])
        print(
            "nonquiet reply bytes",
            device.answers,
            "matched",
            device.colors,
            "meter/near/sent/response",
            device.meter,
        )
        assert device.closed and device.units >= 24 and sum(device.answers) > 24000
        if mode == "new":
            assert all(device.meter) and device.cut == 0


if __name__ == "__main__":
    assert __debug__ and os.geteuid() != 0 and str(Path.cwd()) == "/var/lib/minicpm-go"
    assert sys.argv[1:] in (["--map", "new"], ["--map", "baseline"])
    signal.alarm(69)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        asyncio.run(test(sys.argv[2]))
    except Exception as e:
        import traceback

        for err in (e, e.__cause__, e.__context__):
            if err is not None:
                print(
                    "failed",
                    type(err).__name__,
                    getattr(getattr(err, "response", None), "status_code", None),
                    [
                        (Path(fr.filename).name, fr.lineno)
                        for fr in traceback.extract_tb(err.__traceback__)[-4:]
                    ],
                )
        sys.exit(1)
