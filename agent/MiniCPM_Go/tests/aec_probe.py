"""Synthetic tests by default. --device explicitly enables 3s local microphone/low tone."""

import asyncio, ctypes as c, math, sys, time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "app"))
import duplex


def simulated():
    import numpy as np

    lib = duplex.bind()
    # Band limited far signal with two paths and independent local speech.
    fs = 16000
    rng = np.random.default_rng(6690)
    count = fs * 12
    src = rng.normal(0, 1, count // 2)
    far = np.convolve(src, [0.25, 0.5, 0.25], mode='same')
    play = (np.interp(np.arange(count * 3 // 2) / 3, np.arange(len(src)), far) * 6000).astype('<i2')
    echo = np.zeros(count)
    # Match the source at 16 kHz more closely, without modelling the actual air path.
    ref = np.interp(np.arange(count) * 1.5, np.arange(len(play)), play)
    for ms, w in [(72, 0.56), (103, 0.14)]:
        echo[ms * 16 :] += w * ref[: -ms * 16]
    near = np.zeros(count)
    near[-2 * fs :] = np.convolve(rng.normal(0, 1, fs * 2), [0.2, 0.6, 0.2], mode='same') * 3800
    mic = np.clip(echo + near, -32767, 32767).astype('<i2')
    out = np.zeros(count, dtype='<i2')
    p = lib.go_filter()
    assert p
    try:
        start = time.process_time()
        for i in range(count // 320):
            assert lib.go_step(
                p, mic.ctypes.data + i * 640, play.ctypes.data + i * 960, out.ctypes.data + i * 640
            )
        elapsed = time.process_time() - start
    finally:
        lib.go_free_filter(p)
    tail = slice(7 * fs, 10 * fs)
    reduction = 20 * math.log10(
        np.linalg.norm(echo[tail]) / max(1, np.linalg.norm(out[tail].astype(float)))
    )
    x, y = out[-2 * fs :].astype(float), near[-2 * fs :]
    from numpy.fft import rfft, irfft

    corr = float(
        np.max(np.abs(irfft(rfft(x, 65536) * np.conj(rfft(y, 65536)))[:1000]))
        / (np.linalg.norm(x) * np.linalg.norm(y))
    )
    print(
        'synthetic AEC',
        round(reduction, 1),
        'dB; double-talk correlation',
        round(corr, 3),
        'CPU',
        round(100 * elapsed / 12, 2),
        'percent-core',
    )
    assert reduction > 10 and corr > 0.6


async def physical():
    from live import resources, DeviceMedia
    from media_diag import signal
    import numpy as np

    with resources():
        media = DeviceMedia()
        try:
            await media.open()
            assert media.duplex
            start = time.monotonic()
            units = []
            stats = (c.c_uint64 * 3)()
            d = media.duplex
            for i in range(30):
                if i == 2:
                    noise = np.random.default_rng(181).normal(0, 1, 24000 * 3)
                    soft = np.convolve(noise, np.hanning(11) / 5, mode="same") * 420
                    await media.play(np.clip(soft[:62400], -640, 640).astype("<i2").tobytes())
                if i == 15:
                    d.lib.go_meter(d.ptr, 1, stats)
                if i == 26:
                    d.lib.go_meter(d.ptr, 0, stats)
                raw = await media.duplex.read()
                units.append(float(np.mean(np.frombuffer(raw, '<i2').astype(float) ** 2)))
            await media.silence()
            n, xruns, drops = media.duplex.stat()
            print(
                'ALSA native 20 ms frames',
                n,
                'xruns',
                xruns,
                'drops',
                drops,
                'RMS dBFS',
                round(10 * math.log10(max(1, sum(units) / len(units)) / 32768**2), 1),
            )
            print("elapsed", round(time.monotonic() - start, 3))
            print("capture overruns", media.duplex.lib.go_stat(media.duplex.ptr, 3))
            assert stats[2] > 0 and stats[0] > 0
            print(
                "in-room total energy reduction",
                round(10 * math.log10(stats[0] / max(1, stats[1])), 1),
                "dB",
                stats[2],
                "samples",
            )
            assert 2.9 <= time.monotonic() - start <= 3.4
            assert n >= 150 and drops == 0 and xruns == 0 and sum(units) > 0
        finally:
            await media.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--device"]:
        asyncio.run(physical())
    else:
        simulated()
