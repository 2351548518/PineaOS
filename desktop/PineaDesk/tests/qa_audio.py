"""Idle local acoustic loop. No network, media files or capture retention."""

import ctypes as C, time, sys, asyncio, resource, os, signal
from pathlib import Path

root = Path(__file__).resolve().parents[1]
qa = root / "qa44"
sys.path[:0] = [str(qa / "mgo/app"), str(qa / "app"), str(root / "tools"), str(root / "tests")]
from shade import Speaker
from duplex import Duplex
from ambient_voice import NearEnd
from activate import idle
from verify_buddy import maintenance
from device import state
import numpy as np


async def probe(pid, level):
    pump = Duplex()
    energy = (C.c_uint64 * 3)()
    pump.lib.go_meter(pump.ptr, 1, energy)
    gate = NearEnd()
    gain = 10 ** ((level - 100) * 0.48 / 20)
    amplitude = min(520, 45 / gain)
    samples = np.arange(24000)
    tone = (np.sin(2 * np.pi * 870 * samples / 24000) * amplitude).astype("<i2")
    interrupted = meter = active = 0
    start = time.monotonic()
    try:
        for step in range(37):
            assert state() == f"{pid} home"
            if step in (2, 13, 22):
                await pump.write(tone.tobytes())
            rms = float(np.std(np.frombuffer(await pump.read(), "<i2"))) / 32768
            info = pump.playback()
            meter += int(rms > 0)
            active += int(info[3] > 0)
            interrupted += int(gate.native(rms, info, time.monotonic()))
        pump.silence()
        await asyncio.sleep(0.08)
        pump.lib.go_meter(pump.ptr, 0, energy)
        frames, xruns, drops = pump.stat()
        remaining, stalls, delay, _ = pump.playback()
        print(
            "Local low-level audio: elapsed s",
            round(time.monotonic() - start, 2),
            "frames",
            frames,
            "xruns",
            xruns,
            "drops",
            drops,
            "rebuffer",
            stalls,
            "delay ms",
            delay,
        )
        print(
            "mic nonzero windows",
            meter,
            "of 37, output active",
            active,
            "local cuts",
            interrupted,
            "pending after cut",
            remaining,
            "samples metered",
            energy[2],
        )
        assert meter and not (xruns or drops or stalls or remaining) and frames >= 185
    finally:
        pump.close()


if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] == ["--idle-local"] and os.geteuid() == 0
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(23)
    with maintenance():
        token = idle()
        paths = [Path("/proc/asound/card0/pcm" + n + "/sub0/status") for n in ("0c", "1p")]
        assert all(p.read_text().strip() == "closed" for p in paths)
        speaker = Speaker()
        level = speaker.read()
        assert level is not None and level > 0
        try:
            asyncio.run(probe(token[0], level))
        finally:
            assert speaker.read() == level and all(p.read_text().strip() == "closed" for p in paths)
            speaker.close()
            print("Playback level unchanged, both streams closed.")
