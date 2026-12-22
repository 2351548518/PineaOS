"""One opt-in synthetic O5 session. No media devices, account data in logs or agent dispatch."""

import asyncio, base64, hashlib, io, json, os, sys, time, wave
from contextlib import suppress
from pathlib import Path
from PIL import Image

sys.path[:0] = ["/maixapp/apps/minicpm_go", "/opt/pineacam/minicpm-go/app"]
import ambient_voice as pet
import protocol as wire
import live

assert os.getuid() != 0 and sys.argv[1] in ("pet", "go")
video = sys.argv[1] == "pet"
sample = wire.REFERENCE.read_bytes()
assert (
    hashlib.sha256(sample).hexdigest()
    == "d9debf2df66bc08e9813ab0f9defc36be9c1cfc3fa2038db8700c57556a3ba85"
)
with wave.open(io.BytesIO(sample)) as f:
    assert f.getparams()[:3] == (1, 2, 16000)
    voice = f.readframes(48000)
tile = io.BytesIO()
Image.new("RGB", (192, 144), "#33AA99").save(tile, format="JPEG")
frame = wire.encode(tile.getvalue())
phase = "connect"


async def run():
    global phase
    start = time.monotonic()
    async with asyncio.timeout(33), wire.connect(False, video) as ws:
        phase = "init"
        if video:
            await pet.handshake(ws, pet.init_packet(4, sample))
        else:
            await wire.handshake(ws, list(wire.foreground_tools()))
        print(sys.argv[1], "session.created ms", int(1000 * (time.monotonic() - start)), flush=True)
        phase = "stream"
        sent = replies = audio = 0
        try:
            for n in range(1, 12):
                pcm = live.encode_pcm(voice[(n - 1) * 32000 : n * 32000].ljust(32000, b"\0"))
                packet = (
                    {
                        "type": "input.append",
                        "input": {"audio": wire.encode(pcm), "video_frames": [frame]},
                    }
                    if video
                    else wire.audio_packet(n, pcm)
                )
                await ws.send(json.dumps(packet))
                sent += 1
                end = time.monotonic() + 1
                while time.monotonic() < end:
                    try:
                        msg = json.loads(
                            await asyncio.wait_for(ws.recv(), max(0.001, end - time.monotonic()))
                        )
                    except TimeoutError:
                        break
                    tag = msg.get("type", "")
                    if tag in ("error", "session.closed"):
                        raise RuntimeError("closed")
                    if tag.startswith("response."):
                        replies += 1
                    if tag in ("response.spoken.delta", "response.output_audio.delta") or (
                        tag == "response.output.delta" and msg.get("kind") == "audio"
                    ):
                        if (
                            msg.get("audio")
                            or msg.get("audio_base64")
                            or msg.get("delta")
                            or msg.get("data")
                        ):
                            audio += 1
                if audio and n >= 5:
                    break
        finally:
            print("units", sent, "response events", replies, "audio events", audio, flush=True)
            with suppress(Exception):
                await ws.send('{"type":"session.close"}')
        assert replies > 0


try:
    asyncio.run(run())
except Exception as exc:
    print("failure", phase, type(exc).__name__)
    sys.exit(1)
