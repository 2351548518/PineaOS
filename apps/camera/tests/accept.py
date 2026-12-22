"""Real ISP and codec test. Media lives only inside a private tmpfs directory."""

import sys, subprocess, tempfile, time, os, resource
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "camera/app"), str(BASE.parent / "desk/tools")]


def durations(path):
    """Seconds per track, only from ISO BMFF headers in a short private test clip."""
    import struct

    def boxes(buf):
        i = 0
        while i + 8 <= len(buf):
            size, k = struct.unpack_from(">I4s", buf, i)
            if size < 8 or i + size > len(buf):
                break
            yield k, buf[i + 8 : i + size]
            i += size

    d = {}
    with path.open("rb") as src:
        while True:
            h = src.read(8)
            if len(h) != 8:
                break
            size, k = struct.unpack(">I4s", h)
            assert size >= 8
            if k == b"moov":
                assert size < 1024 * 1024
                moov = src.read(size - 8)
                break
            src.seek(size - 8, 1)
    for k, track in boxes(moov):
        if k != b"trak":
            continue
        media = dict(boxes(dict(boxes(track))[b"mdia"]))
        name = media[b"hdlr"][8:12]
        a = media[b"mdhd"]
        scale, span = struct.unpack_from(">IQ" if a[0] else ">II", a, 20 if a[0] else 12)
        d[name] = span / scale
    return d


def child(mode, folder):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path.insert(0, "/opt/pineacam/apps16/sdk")
    from capture_adapter import CaptureAdapter
    from PIL import Image

    root = Path(folder)
    assert root.parent == Path("/run") and root.name.startswith("pinea17-")
    p = root / "picture"
    m = root / "video"
    a = CaptureAdapter((p, m))

    def call(k, v):
        msg = a.request(k, v)
        print("TEST", k, v, msg, a.error, flush=True)
        assert msg and msg[1] not in ("busy", "muted", "space", "error", "partial")

    def frames(n):
        for i in range(n):
            out = a.read()
            assert out and out[0] == "frame", (a.error, out)
        assert len(a.media("@camera", 512, 288)[2]) == 512 * 288 * 3

    try:
        if mode == "ui":
            sys.path.insert(0, "/opt/pineacam/apps16/sdk")
            from pinea_runtime import Application

            with Application("camera", adapter=a) as page:

                def tap(x, y):
                    page.touch(x, y, True)
                    page.touch(x, y, False)

                def render(seconds):
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        page.poll()
                        if page.dirty:
                            assert len(page.frame()) == 921600
                        assert not a.error and not page.errors

                page.frame()
                render(1.0)
                assert page.frames >= 4
                for pair in [
                    (549, 420),
                    (540, 192),
                    (301, 206),
                    (488, 401),
                    (520, 44),
                    (239, 420),
                    (576, 224),
                ]:
                    tap(*pair)
                assert a.work and a.mic
                start = time.monotonic()
                render(2.5)
                elapsed = time.monotonic() - start
                tap(576, 224)
                assert not a.work and not a.error
                (video,) = m.glob("*/*.mp4")
                d = durations(video)
                print(
                    "TEST Rust UI video & audio ms",
                    round(d[b'vide'] * 1000),
                    round(d[b'soun'] * 1000),
                    "wall ms",
                    round(elapsed * 1000),
                    "fps",
                    a.fps,
                    flush=True,
                )
                assert abs(elapsed - d[b'vide']) < 0.35 and abs(d[b'vide'] - d[b'soun']) < 0.06
                tap(394, 420)
                assert page.result == "open:photos"
            return
        call("model", "camera")
        frames(9)
        if mode == "photo":
            call("option", "resolution 2")
            frames(6)
            call("option", "raw 1")
            frames(9)
            call("option", "stamp 1")
            call("capture", "photo")
            (pic,) = p.glob("*/*.jpg")
            (small,) = p.glob("*/.thumbnail/*.jpg")
            (raw,) = p.glob("*/*.raw")
            with Image.open(pic) as im:
                assert im.size == (2560, 1440)
                im.verify()
            with Image.open(small) as im:
                assert im.size == (192, 108)
                im.verify()
            assert raw.stat().st_size >= 2560 * 1440
            print(
                "TEST JPEG thumbnail RAW verified",
                pic.stat().st_size,
                raw.stat().st_size,
                flush=True,
            )
            call("option", "raw 0")
            call("option", "resolution 0")
            frames(7)
        else:
            if mode == "audio":
                call("option", "audio 1")
            if mode == "lapse":
                call("option", "resolution 0")
                call("option", "interval 1")
            call("capture", "start")
            until = time.monotonic() + (3.7 if mode == "lapse" else 2.1)
            while time.monotonic() < until:
                frames(1)
            call("capture", "stop")
            (video,) = m.glob("*/*.mp4")
            info = subprocess.run(["ffmpeg", "-i", str(video)], capture_output=True).stderr
            assert b"Video: h264" in info and (b"Audio: aac" in info) == (mode == "audio")
            r = subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video),
                    "-frames:v",
                    "2",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
            )
            assert not r.returncode
            print(
                "TEST MP4 validated", mode, video.stat().st_size, "bytes", a.fps, "fps", flush=True
            )
    finally:
        a.close()


def run(modes):
    from verify_buddy import maintenance, idle

    with maintenance():
        previous = idle()
        for mode in modes:
            assert mode in ("audio", "video", "lapse", "photo", "ui") and previous == idle()
            with tempfile.TemporaryDirectory(prefix="pinea17-", dir="/run") as folder:
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "-u", __file__, "--child", mode, folder],
                    capture_output=True,
                    timeout=40,
                )
                print("Case", mode, "exit", r.returncode)
                for line in r.stdout.decode("utf8", "ignore").splitlines():
                    if line.startswith("TEST"):
                        print(line[:166])
                if r.returncode:
                    import re

                    print("lines", re.findall(rb'accept.py", line (\d+)', r.stderr))
                    raise RuntimeError("Failed camera case " + mode)
            assert not Path(folder).exists()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    if sys.argv[1] == "--child":
        child(*sys.argv[2:])
    elif sys.argv[1] == "--idle-private":
        run(sys.argv[2:])
    else:
        raise SystemExit(2)
