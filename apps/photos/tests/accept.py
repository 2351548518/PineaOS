"""Offline Photos acceptance. Never opens the system picture or video trees.

By default PCM goes only to in-memory fake devices and, if installed, a
private ALSA null device. --low-audio is a separate, explicit one-shot test.
"""

import argparse
import array
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "app")]
import test_gallery as fixtures
from gallery_adapter import GalleryAdapter, _speaker, FRAME_BYTES, RATE


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def quiet_block(raw, first):
    """Bound the generated marker to 0.46% full scale with 40 ms ramps."""
    samples = array.array("h")
    samples.frombytes(raw)
    for i, value in enumerate(samples):
        at = first + i
        fade = max(0, min(960, at - RATE, RATE + 5760 - at))
        samples[i] = round(max(-150, min(150, value / 24)) * fade / 960)
    return samples.tobytes()


class MonitoredSink:
    def __init__(self, folder, low):
        self.low, self.stdin, self.frames, self.peak = low, self, 0, 0
        if low:
            # Exactly the production output, with mandatory PCM attenuation.
            self.process = _speaker()
        else:
            # No ALSA system defaults. This test writes zeros even to null.
            config = folder / "null.conf"
            config.write_text("pcm.null { type null }\n", encoding="ascii")
            env = dict(os.environ, ALSA_CONFIG_PATH=str(config))
            self.process = subprocess.Popen(
                [
                    "/usr/bin/aplay",
                    "-q",
                    "-D",
                    "null",
                    "-t",
                    "raw",
                    "-f",
                    "S16_LE",
                    "-c",
                    "1",
                    "-r",
                    str(RATE),
                    "--period-size=480",
                    "--buffer-size=2400",
                    "--start-delay=20000",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                bufsize=0,
            )
            os.set_blocking(self.process.stdin.fileno(), False)

    def write(self, raw):
        require(len(raw) == FRAME_BYTES and self.frames < 30, "unexpected synthetic PCM length")
        quiet = quiet_block(raw, self.frames * (FRAME_BYTES // 2))
        self.frames += 1
        self.peak = max(self.peak, max(abs(n) for n in memoryview(quiet).cast("h")))
        require(self.peak <= 150, "peak limiter failed")
        return self.process.stdin.write(quiet if self.low else bytes(len(quiet)))

    def kill(self):
        self.process.kill()

    def close(self):
        self.process.stdin.close()

    def wait(self, timeout=None):
        return self.process.wait(timeout=timeout)


def sound_case(folder, low=False):
    pictures, movies = folder / "picture", folder / "video"
    pictures.mkdir()
    movie = movies / "2026-09-10" / "104533_000104.mp4"
    movie.parent.mkdir(parents=True)
    movie.write_bytes(fixtures.SOUND_MOVIE)
    outputs = []

    def output():
        require(not outputs, "unexpected repeat playback")
        outputs.append(MonitoredSink(folder, low))
        return outputs[0]

    driver = GalleryAdapter(pictures, movies, speaker_factory=output)
    try:
        require(not outputs, "opened speaker before playback")
        request = driver.request("video_play", str(movie))
        require(request == ("video_state", "starting"), "cannot start generated movie")
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            item = driver.read()
            if item == ("video_state", "ended"):
                break
            if item in (
                ("video_audio", "unavailable"),
                ("video_state", "error"),
                ("video_state", "unsupported"),
            ):
                raise RuntimeError("synthetic playback failed")
            time.sleep(0.01)
        else:
            raise RuntimeError("synthetic playback timed out")
        require(len(outputs) == 1 and outputs[0].frames == 30, "missing PCM frames")
        require(0 < outputs[0].peak <= 150, "missing or oversized marker")
        require(outputs[0].process.poll() == 0, "ALSA sink did not finish")
    finally:
        driver.close()
    require(not driver._worker.is_alive(), "decoder not released")
    print(
        "PASS",
        "single low-level speaker test" if low else "private ALSA null",
        "30 frames, peak limited to 150/32768",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-tests", type=Path, help="ARM64 executable built by build.py --test")
    parser.add_argument(
        "--low-audio",
        action="store_true",
        help="also play one synthetic 240 ms marker at <= 0.46%% amplitude",
    )
    parser.add_argument("--audio-only", action="store_true", help="skip the full regression suite")
    args = parser.parse_args()
    can_play = sys.platform == "linux" and Path("/usr/bin/aplay").is_file()
    if args.low_audio and not can_play:
        parser.error("board audio player not installed")
    with tempfile.TemporaryDirectory(prefix="pinea-photos-") as temp:
        base = Path(temp).resolve()
        if not args.audio_only:
            result = unittest.TextTestRunner(verbosity=1).run(
                unittest.defaultTestLoader.loadTestsFromModule(fixtures)
            )
            require(result.wasSuccessful(), "media regression failed")
            tests = args.rust_tests or ROOT / "build/tests"
            if args.rust_tests or (
                sys.platform == "linux"
                and platform.machine() in ("aarch64", "arm64")
                and tests.is_file()
            ):
                subprocess.run(
                    [str(tests.resolve(strict=True)), "--test-threads=1"],
                    env=dict(os.environ, TMPDIR=str(base)),
                    cwd=base,
                    timeout=60,
                    check=True,
                )
            else:
                print("SKIP ARM64 Photos test executable unavailable", flush=True)
        if can_play:
            folder = base / "silent"
            folder.mkdir()
            sound_case(folder)
        else:
            print("SKIP ALSA null unavailable", flush=True)
        if args.low_audio:
            folder = base / "one-shot"
            folder.mkdir()
            sound_case(folder, low=True)


if __name__ == "__main__":
    main()
