"""Short hardware concurrency check. No API client, external socket, playback or recording."""

import hashlib, io, json, os, resource, signal, socket, subprocess, sys, time
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "qa34"
GO = Path("/maixapp/apps/minicpm_go")
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

# Run this tiny reader as the same audio-only identity as the O5 worker, without
# credentials, a network client, media writes, or any return path for raw data.
MIC = """
import asyncio,sys,signal,ctypes,os
sys.path.insert(0,"/maixapp/apps/minicpm_go")
from duplex import Duplex
assert os.getuid()!=0 and ctypes.CDLL(None).prctl(1,signal.SIGKILL,0,0,0)==0
signal.alarm(7)
async def main():
    d=Duplex()
    n=0
    try:
        for i in range(36):
            assert len(await d.read())==3200
            n+=1
        print(n, *d.stat())
    finally:d.close()
asyncio.run(main())
"""


def run():
    sys.path[:0] = [str(STAGE / "app"), str(ROOT / "tools"), str(ROOT / "tests")]
    import buddy_io as io34
    from activate import idle
    from verify_buddy import maintenance
    from device import only, state, pressed, PENDING, lamp, DEVICE_OPEN

    assert Path(io34.__file__).resolve() == STAGE / "app/buddy_io.py"
    io34.GO = STAGE / "go"
    with maintenance(), DEVICE_OPEN() as touch:
        token = idle()

        def safe():
            assert not pressed(touch.fileno()) and not PENDING.exists()
            assert state() == str(token[0]) + " home" and lamp() > 0

        safe()
        cam = io34.Camera(time.monotonic())
        child = None
        try:
            start = time.monotonic()
            while not cam.ready and time.monotonic() - start < 10:
                safe()
                cam.poll(time.monotonic())
                time.sleep(0.025)
            assert cam.ready and cam.set_preview(True)
            until = time.monotonic() + 2
            while not cam.preview and time.monotonic() < until:
                safe()
                cam.poll(time.monotonic())
                time.sleep(0.024)
            assert len(cam.preview) == 192 * 144 * 3 and cam.set_video(True, time.monotonic())
            print("Local preview ready. No upload.")
            before = cam.preview_id
            child = subprocess.Popen(
                [
                    "/usr/bin/setpriv",
                    "--reuid=minicpm-go",
                    "--regid=minicpm-go",
                    "--groups=audio",
                    "--no-new-privs",
                    "--pdeathsig=KILL",
                    "/usr/local/bin/python3",
                    "-IBu",
                    "-c",
                    MIC,
                ],
                env=io34.QUIET,
                cwd="/",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            start = time.monotonic()
            stamps = []
            while child.poll() is None and time.monotonic() - start < 8:
                safe()
                now = time.monotonic()
                cam.poll(now)
                msg = cam.take_video()
                if msg:
                    with Image.open(io.BytesIO(msg[9:]), formats=["JPEG"]) as im:
                        assert im.size == (640, 480)
                        im.load()
                    stamps.append(cam.video_at)
                    del msg
                time.sleep(0.02)
            out, err = child.communicate(timeout=1)
            print(
                "mic rc",
                child.returncode,
                "samples of 100 ms and driver counters",
                out.decode("ascii").strip(),
                "JPEG frames",
                len(stamps),
                "previews",
                cam.preview_id - before,
            )
            if child.returncode:
                print("audio diagnostic", err[-240:].decode(errors="replace"))
            assert child.returncode == 0 and out.startswith(b"36 ")
            assert len(stamps) >= 5 and cam.preview_id - before >= 16
            print(
                "maximum JPEG gap ms", round(1000 * max(b - a for a, b in zip(stamps, stamps[1:])))
            )
            assert cam.set_video(False, time.monotonic())
            end = time.monotonic() + 0.8
            count = cam.preview_id
            while time.monotonic() < end:
                safe()
                cam.poll(time.monotonic())
                assert cam.take_video() is None
                time.sleep(0.02)
            assert cam.preview_id > count and only("pinea_desk") == token
        finally:
            if child and child.poll() is None:
                child.kill()
                child.wait()
            cam.close()
        assert not io34.BUSY.exists()
        print("PASS, no playback, leases released")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle-local"]:
        raise SystemExit(2)
    run()
