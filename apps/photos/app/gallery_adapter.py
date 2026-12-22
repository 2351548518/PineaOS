"""Bounded, offline media decoder for the Rust Photos app.

One worker, one latest frame and an optional audio pipe. The desktop polls read().
No shell, ffprobe, network protocols, media exports or filesystem cache.
"""

import os
import shutil
import stat
import struct
import subprocess
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps

PICTURES = "/maixapp/share/picture"
VIDEOS = "/maixapp/share/video"
FPS = 15
RATE = 24000
FRAME_BYTES = 2 * RATE // FPS
BILINEAR = getattr(Image, "Resampling", Image).BILINEAR


def _identity(st):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not st.st_size:
        raise ValueError("not a regular media file")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


@contextmanager
def _source(item):
    path, stamp = item
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as stream:
        if _identity(os.fstat(stream.fileno())) != stamp or path.resolve() != path:
            raise ValueError("media changed")
        if os.name == "posix" and os.readlink(f"/proc/self/fd/{stream.fileno()}") != str(path):
            raise ValueError("invalid file descriptor")
        yield stream


def _fit(im, w, h, zoom):
    if zoom or w <= 220:
        return ImageOps.fit(im, (w, h), method=BILINEAR)
    scale = min(w / im.width, h / im.height)
    size = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    return im if size == im.size else im.resize(size, BILINEAR)


def _photo(item, w, h, zoom):
    with _source(item) as stream:
        with Image.open(stream, formats=["JPEG", "PNG", "BMP"]) as im:
            a, b = sorted(im.size)
            if a < 2 or b > min(10000, 100 * a) or a * b > 24_000_000:
                return None
            im.draft("RGB", (w, h))
            if im.width * im.height > 4_600_000:
                return None
            im.thumbnail((max(w, h) * 2,) * 2, BILINEAR)
            return _fit(ImageOps.exif_transpose(im).convert("RGB"), w, h, zoom)


def _tracks(stream, length):
    """Read only bounded box headers. Never read the MP4 sample table or mdat."""
    remaining = 4096
    duration, avc, audio = 0.0, False, False
    hierarchy = (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd")

    def boxes(begin, end, depth):
        nonlocal remaining, duration, avc, audio
        while begin + 8 <= end:
            remaining -= 1
            if remaining < 0:
                raise ValueError("too many boxes")
            stream.seek(begin)
            size, kind = struct.unpack(">I4s", stream.read(8))
            if size == 1:
                (size,) = struct.unpack(">Q", stream.read(8))
            elif not size:
                size = end - begin
            body = stream.tell()
            begin += size
            if not body <= begin <= end:
                raise ValueError("invalid box")
            if depth == 1 and kind == b"mvhd":
                version = stream.read(1)
                if version not in (b"\0", b"\1"):
                    raise ValueError("invalid version")
                wide = version == b"\1"
                stream.seek(body + (20 if wide else 12))
                if stream.tell() + (12 if wide else 8) > begin:
                    raise ValueError("invalid duration")
                rate, ticks = struct.unpack(
                    ">IQ" if wide else ">II", stream.read(12 if wide else 8)
                )
                if rate:
                    duration = ticks / rate
            elif depth == len(hierarchy) and kind in (b"avc1", b"avc3"):
                if body + 28 > begin:
                    raise ValueError("truncated sample entry")
                stream.seek(body + 24)
                w, h = struct.unpack(">HH", stream.read(4))
                if not (1 <= w <= 4096 and 1 <= h <= 4096 and w * h <= 4096 * 2160):
                    raise ValueError("oversized movie")
                avc = True
            elif depth == len(hierarchy) and kind in (
                b"mp4a",
                b"alac",
                b"lpcm",
                b"sowt",
                b"twos",
                b"Opus",
                b"ac-3",
                b"ec-3",
                b"fLaC",
            ):
                audio = True
            elif depth < len(hierarchy) and kind == hierarchy[depth]:
                boxes(body + (8 if kind == b"stsd" else 0), begin, depth + 1)
            if depth == 0 and kind == b"moov":
                return

    boxes(0, length, 0)
    if not avc or not 0 < duration <= 86400:
        raise ValueError("expected H.264 MP4")
    return duration, audio


def _duration(stream, length):
    return _tracks(stream, length)[0]


def _speaker():
    # Fixed board output. Never change mixer levels or the system mute state.
    if os.name != "posix":
        raise OSError("no board output")
    proc = subprocess.Popen(
        [
            "/usr/bin/aplay",
            "-q",
            "-D",
            "plughw:0,1",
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
        bufsize=0,
    )
    try:
        # Each write is <= Linux PIPE_BUF. A busy device cannot stall navigation.
        os.set_blocking(proc.stdin.fileno(), False)
        return proc
    except BaseException:
        proc.kill()
        proc.stdin.close()
        proc.wait()
        raise


def _terminate(proc):
    if proc is not None:
        try:
            proc.kill()
        except OSError:
            pass


def _input(stream, item, offset, ffmpeg, video):
    src, kwargs = str(item[0]), {}
    if os.name == "posix":
        src = f"/proc/self/fd/{stream.fileno()}"
        kwargs["pass_fds"] = (stream.fileno(),)
    else:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    args = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
    ]
    args += ["-c:v", "h264"] if video else ["-vn"]
    if offset:
        args += ["-ss", "%.6f" % offset]
    return args + ["-i", src], kwargs


def _soundtrack(item, offset, ffmpeg):
    with _source(item) as stream:
        args, kwargs = _input(stream, item, offset, ffmpeg, False)
        # Insert silence for delayed audio and account for edits/encoder padding.
        args += [
            "-map",
            "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-threads",
            "1",
            "-ac",
            "1",
            "-af",
            "aresample=async=1:first_pts=0",
            "-ar",
            str(RATE),
            "-c:a",
            "pcm_s16le",
            "-f",
            "s16le",
            "pipe:1",
        ]
        return subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )


def _frame(pipe):
    magic = pipe.readline(16)
    if not magic:
        return None
    if magic != b"P6\n":
        raise ValueError("bad frame")
    w, h = map(int, pipe.readline(32).split())
    if not (1 <= w <= 640 and 1 <= h <= 480) or pipe.readline(16) != b"255\n":
        raise ValueError("invalid frame bounds")
    return Image.frombytes("RGB", (w, h), pipe.read(w * h * 3))


class GalleryAdapter:
    """Use only after Photos is opened. close() invalidates all pending work."""

    def __init__(self, pictures=PICTURES, videos=VIDEOS, *, speaker_factory=None):
        self._pictures, self._videos = Path(pictures), Path(videos)
        self._ffmpeg = (
            "/usr/local/bin/ffmpeg"
            if os.name == "posix" and os.path.isfile("/usr/local/bin/ffmpeg")
            else shutil.which("ffmpeg")
        )
        self._cv = threading.Condition()
        self._closed = False
        self._jobs, self._cache, self._events = OrderedDict(), OrderedDict(), OrderedDict()
        # A failed still or movie poster should not be retried for every
        # target size or page flip. A changed stamp makes it eligible again.
        self._ignored = OrderedDict()
        self._epoch, self._job, self._proc = 0, None, None
        self._movie, self._play, self._paused = None, None, False
        self._speaker_factory = _speaker if speaker_factory is None else speaker_factory
        self._speaker = self._pcm = self._speaker_lease = None
        self._sound_deadline = None
        self._muted = self._has_track = self._sound_error = False
        self._image, self._deadline, self._pos = None, None, -1
        self._worker = threading.Thread(target=self._run, name="photos-reader", daemon=True)
        self._worker.start()

    def _item(self, value, movie=False):
        try:
            path = Path(value)
            mp4 = path.suffix.lower() == ".mp4"
            if not mp4 and (movie or path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp")):
                return None
            parts = path.relative_to(self._videos if mp4 else self._pictures).parts
            if not path.is_absolute() or not 1 <= len(parts) <= 4:
                return None
            if any(p.startswith(".") or ":" in p or not p.isprintable() for p in parts):
                return None
            if path.resolve(strict=True) != path:
                return None
            stamp = _identity(path.lstat())
            if not mp4 and stamp[2] > 16 * 1024 * 1024:
                return None
            return path, stamp
        except (OSError, ValueError, TypeError, RuntimeError):
            return None

    def media(self, path, w, h, zoom):
        if not (0 < w <= 640 and 0 < h <= 480) or self._closed:
            return None
        with self._cv:
            if self._movie and str(self._movie[0]) == path and self._image is not None:
                frame = self._image
            else:
                frame = None
        if frame is not None:
            return _fit(frame, w, h, zoom)
        item = self._item(path)
        if item is None:
            return None
        key = item, w, h, bool(zoom)
        with self._cv:
            if self._closed or item in self._ignored:
                return None
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            if key != self._job and not self._play and not self._movie:
                self._jobs[key] = True
                self._jobs.move_to_end(key)
                while len(self._jobs) > 6:
                    self._jobs.popitem(last=False)
                self._cv.notify()
        return None

    def _cancel(self):
        self._epoch += 1
        self._play = self._movie = self._image = None
        self._paused, self._pos = False, -1
        self._has_track = self._sound_error = False
        self._events.clear()
        self._jobs.clear()
        self._kill()
        self._cv.notify_all()

    def _kill(self):
        _terminate(self._proc)
        _terminate(self._pcm)
        self._silence()

    def _open_speaker(self):
        # Called with _cv held. Take ownership only on the first audible frame.
        from pinea_hal import device

        self._speaker_lease = device.acquire("speaker")
        try:
            self._speaker = self._speaker_factory()
        except BaseException:
            self._release_speaker()
            raise

    def _release_speaker(self):
        lease, self._speaker_lease = self._speaker_lease, None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)

    def _silence(self):
        # Called under the condition lock. Immediately discard pre-pause audio.
        out, self._speaker = self._speaker, None
        if out is not None:
            try:
                _terminate(out)
                try:
                    out.stdin.close()
                finally:
                    out.wait()
            finally:
                self._release_speaker()

    def _audio_status(self):
        if not self._has_track:
            return "none"
        if self._sound_error:
            return "unavailable"
        return "muted" if self._muted else "ready"

    def request(self, key, value):
        with self._cv:
            if self._closed:
                return "video_state", "error"
            if key == "video_stop":
                self._cancel()
                return "media_ready", ""
            if key == "video_play":
                self._cancel()
                item = self._item(value, movie=True)
                if item is None or not self._ffmpeg:
                    return "video_state", "unsupported"
                self._movie = item
                self._play = item, 0
                self._cv.notify_all()
                return "video_state", "starting"
            if self._movie is not None and key == "video_seek":
                if (
                    not isinstance(value, str)
                    or not value.isascii()
                    or not value.isdigit()
                    or len(value) > 4
                ):
                    return "video_state", "error"
                target = min(1000, int(value))
                frame, item, paused = self._image, self._movie, self._paused
                self._cancel()
                self._image, self._movie, self._paused = frame, item, paused
                self._play = item, target
                self._cv.notify_all()
                return "video_pos", str(target)
            if self._movie is not None and key in ("video_pause", "video_resume"):
                self._paused = key == "video_pause"
                if self._paused:
                    self._silence()
                self._events.pop("video_state", None)
                self._cv.notify_all()
                return "video_state", "paused" if self._paused else "playing"
            if self._movie is not None and key == "video_mute" and value in ("0", "1"):
                self._muted = value == "1"
                if self._muted:
                    self._silence()
                self._events.pop("video_audio", None)
                return "video_audio", self._audio_status()
            return "video_state", "error"

    def read(self):
        with self._cv:
            if self._deadline and time.monotonic() > self._deadline:
                self._kill()
            elif self._sound_deadline and time.monotonic() > self._sound_deadline:
                _terminate(self._pcm)
            return self._events.popitem(last=False) if self._events else None

    def close(self):
        with self._cv:
            self._closed = True
            self._cancel()
            self._cache.clear()
            self._ignored.clear()
        self._worker.join()

    def _run(self):
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._closed or self._play or self._jobs)
                if self._closed:
                    return
                epoch = self._epoch
                play, self._play = self._play, None
                if play is None:
                    self._job, _ = self._jobs.popitem(last=True)
                    item, w, h, zoom = self._job
            if play:
                state = "ended"
                try:
                    self._video(*play, epoch)
                except (ValueError, struct.error):
                    state = "unsupported"
                except Exception:
                    state = "error"
                with self._cv:
                    if epoch == self._epoch:
                        if state != "ended":
                            self._movie = self._image = None
                        self._events["video_state"] = state
                continue
            image = None
            try:
                if item[0].suffix.lower() == ".mp4":
                    with self._decoder(item, epoch, 0, (w, h)) as (pipe, _, __, ___):
                        first = self._next(pipe, epoch)
                        if first:
                            image = _fit(first, w, h, zoom)
                else:
                    image = _photo(item, w, h, zoom)
            except Exception:
                # Negative results are cached until the file changes or is evicted.
                pass
            with self._cv:
                if epoch == self._epoch:
                    if image is None:
                        self._ignored[item] = True
                        while len(self._ignored) > 256:
                            self._ignored.popitem(last=False)
                        for other in tuple(self._jobs):
                            if other[0] == item:
                                del self._jobs[other]
                    else:
                        self._cache[self._job] = image
                    while (
                        len(self._cache) > 10
                        or sum(v.width * v.height for v in self._cache.values() if v) > 700_000
                    ):
                        self._cache.popitem(last=False)
                    self._events["media_ready"] = ""
                self._job = None
            image = first = None

    @contextmanager
    def _decoder(self, item, epoch, target, thumb=None):
        with _source(item) as stream:
            duration, audio = _tracks(stream, item[1][2])
            offset = max(0, min(duration - 1 / FPS, duration * target / 1000))
            stream.seek(0)
            w, h = thumb or (640, 480)
            filters = "" if thumb else f"fps={FPS}:start_time=0:round=up,"
            filters += f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=fast_bilinear"
            args, kwargs = _input(stream, item, offset, self._ffmpeg, True)
            args += ["-map", "0:v:0", "-an", "-sn", "-dn", "-vf", filters]
            if thumb:
                args += ["-frames:v", "1"]
            args += [
                "-threads",
                "1",
                "-pix_fmt",
                "rgb24",
                "-c:v",
                "ppm",
                "-f",
                "image2pipe",
                "pipe:1",
            ]
            proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )
            try:
                with self._cv:
                    if epoch != self._epoch:
                        raise InterruptedError()
                    self._proc = proc
                yield proc.stdout, duration, offset, audio
            finally:
                if not thumb:
                    self._close_sound()
                with self._cv:
                    self._proc = None
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                proc.stdout.close()
                proc.wait()

    def _next(self, pipe, epoch):
        with self._cv:
            if epoch != self._epoch:
                raise InterruptedError()
            self._deadline = time.monotonic() + 5
        try:
            return _frame(pipe)
        finally:
            with self._cv:
                self._deadline = None

    def _close_sound(self, drain=False):
        with self._cv:
            audio, self._pcm = self._pcm, None
            self._sound_deadline = None
            out = self._speaker
            if drain and out is not None:
                out.stdin.close()
            else:
                self._silence()
        if audio is not None:
            _terminate(audio)
            audio.stdout.close()
            audio.wait()
        if drain and out is not None:
            try:
                out.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                _terminate(out)
                out.wait()
            with self._cv:
                if self._speaker is out:
                    self._speaker = None
                    self._release_speaker()

    def _samples(self, item, epoch, at):
        # Exactly 1/FPS seconds of mono samples per decoded frame. Reading
        # advances the audio clock even while muted. Pausing stops both clocks.
        with self._cv:
            if epoch != self._epoch or self._sound_error or not self._has_track:
                return None
            if self._pcm is None and self._muted:
                return None
        if self._pcm is None:
            source = _soundtrack(item, at, self._ffmpeg)
            with self._cv:
                self._pcm = source
                if epoch != self._epoch:
                    return None
        with self._cv:
            self._sound_deadline = time.monotonic() + 2
        try:
            data = self._pcm.stdout.read(FRAME_BYTES)
            if not data:
                failed = self._pcm.wait(timeout=0.2) != 0
                self._close_sound(drain=not failed)
                if failed:
                    raise OSError("audio decoder unavailable")
                with self._cv:
                    if epoch == self._epoch:
                        self._has_track = False
                        self._events["video_audio"] = "none"
            return data
        finally:
            with self._cv:
                self._sound_deadline = None

    def _sound_failed(self, epoch):
        self._close_sound()
        with self._cv:
            if self._epoch == epoch:
                self._sound_error = True
                self._events["video_audio"] = "unavailable"

    def _video(self, item, target, epoch):
        with self._decoder(item, epoch, target) as (pipe, duration, offset, audio):
            with self._cv:
                if epoch != self._epoch:
                    return
                self._has_track = audio
                if audio:
                    self._events["video_audio"] = self._audio_status()
            count = 0
            due = None
            while True:
                image = self._next(pipe, epoch)
                if image is None:
                    if not count:
                        raise OSError("decoder returned no frames")
                    self._close_sound(drain=True)
                    return
                current = offset + count / FPS
                pcm = None
                if audio:
                    try:
                        pcm = self._samples(item, epoch, current)
                    except Exception:
                        self._sound_failed(epoch)
                with self._cv:
                    if epoch != self._epoch:
                        return
                    self._image = image
                    if not count:
                        self._events["video_state"] = "paused" if self._paused else "playing"
                    pos = min(1000, round(1000 * current / duration))
                    if self._pos != pos:
                        self._events["video_pos"] = str(pos)
                        self._pos = pos
                    else:
                        self._events["media_ready"] = ""
                    count += 1
                    # A paused seek publishes the target frame, never its sound.
                    while epoch == self._epoch and self._paused:
                        due = None
                        self._cv.wait()
                    if epoch != self._epoch:
                        return
                    if pcm and not self._muted:
                        try:
                            if self._speaker is None:
                                self._open_speaker()
                            if self._speaker.stdin.write(pcm) != len(pcm):
                                raise OSError("audio buffer full")
                        except Exception:
                            self._sound_failed(epoch)
                    now = time.monotonic()
                    if due is None or now - due > 2 / FPS:
                        due = now
                    due += 1 / FPS
                    while epoch == self._epoch:
                        delay = due - time.monotonic()
                        if not self._paused and delay <= 0:
                            break
                        if self._paused:
                            self._cv.wait()
                            due = time.monotonic()
                        else:
                            self._cv.wait(delay)
                    if epoch != self._epoch:
                        return
