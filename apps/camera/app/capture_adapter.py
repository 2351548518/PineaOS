"""PineaCAM. Two ISP outputs, hardware H.264 and JPEG, no vendor app process."""

from datetime import datetime
from pathlib import Path
import math
import os
import shutil
import subprocess
import tempfile
import time
from pinea_hal import camera as capture, device

SIZES = ((1280, 720), (1920, 1080), (2560, 1440))
OPTIONS = {
    "resolution": (0, 1, 2),
    "bitrate": (0, 4, 8, 12, 20, 35),
    "raw": (0, 1),
    "audio": (0, 1),
    "stamp": (0, 1),
    "light": (0, 1),
    "interval": (0, 1, 2, 5, 10, 30),
    "wb": (0, 1, 2),
    "ev": (-2, -1, 0, 1, 2),
    "iso": (0, 100, 200, 400, 800),
    "shutter": (0, 30, 60, 125, 250, 500, 1000),
}
MB = 1024 * 1024


def _stamp_rows(text, w, h):
    # Cache only the small watermark and its offsets, never camera memory.
    from PIL import Image, ImageDraw

    if w < 284 or h < 54 or w % 2 or h % 2:
        raise ValueError("Invalid NV21 dimensions")
    mask = Image.new("L", (132, 16), 24)
    ImageDraw.Draw(mask).text((5, 2), text, fill=234)
    luma = mask.resize((264, 32), Image.Resampling.NEAREST).tobytes()
    y = (h - 54) * w + 20
    vu = (h + (h - 54) // 2) * w + 20
    return tuple((y + i * w, luma[i * 264 : (i + 1) * 264]) for i in range(32)) + tuple(
        (vu + i * w, b"\x80" * 264) for i in range(16)
    )


def _stamped(raw, rows, required):
    # Borrow unchanged runs for one join. Keep the SDK's normal copy on import
    # so the encoder never depends on the lifetime of this Python buffer.
    with memoryview(raw) as source:
        if len(source) < required:
            raise ValueError("Truncated NV21 frame")
        parts = []
        start = 0
        for offset, patch in rows:
            parts.append(source[start:offset])
            parts.append(patch)
            start = offset + len(patch)
        parts.append(source[start:])
        return b"".join(parts)


def _write(path, data):
    with open(path, "xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _publish(src, target):
    # Same volume. No overwrites, even if a filename was reserved by a second client.
    if src.stat().st_size < 1:
        raise OSError("Empty capture")
    with src.open("rb") as f:
        os.fsync(f.fileno())
    os.chmod(src, 0o600)
    os.link(src, target)
    d = os.open(target.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def _valid_movie(path):
    if not path.is_file() or path.stat().st_size < 1000:
        return False
    # Validate the MP4 container and its media payload without loading the clip.
    kinds = set()
    n = path.stat().st_size
    with path.open("rb") as f:
        while f.tell() + 8 <= n:
            start = f.tell()
            length = int.from_bytes(f.read(4), "big")
            kind = f.read(4)
            if length == 1:
                length = int.from_bytes(f.read(8), "big")
            if length == 0:
                length = n - start
            if length < 8 or start + length > n:
                return False
            if length > 8:
                kinds.add(kind)
            f.seek(start + length)
    return {b"ftyp", b"mdat", b"moov"} <= kinds


class CaptureAdapter(capture.CameraOwner):
    def __init__(self, roots=None):
        self.roots = roots
        self.options = {k: 0 for k in OPTIONS}
        self.options["resolution"] = 1
        self.primary = self.preview = self.frame = None
        self.thumb = self.light = self.error = None
        self._rail_thumb = None
        self.stamp_key = self.stamp_rows = None
        self.paused = False
        self.encoder = self.mic = self.work = self.pcm = self.stream = None
        self.count = self.fps = 0
        self.start = self.rate_start = time.monotonic()
        self._base_luma = None
        self.last_check = 0
        self.capture_attempted = False
        self._mic_lease = None

    def _diag(self, e):
        tb = e.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        self.error = (type(e).__name__, tb.tb_lineno if tb else 0)

    def _dir(self, video):
        if self.roots is None:
            from maix import app

            base = Path(app.get_video_path() if video else app.get_picture_path())
        else:
            base = Path(self.roots[int(video)])
        if not base.is_absolute() or base.is_symlink():
            raise OSError("Invalid media root")
        folder = base / datetime.now().strftime("%Y-%m-%d")
        folder.mkdir(mode=0o755, parents=True, exist_ok=True)
        if folder.is_symlink() or folder.resolve() != base.resolve() / folder.name:
            raise OSError("Invalid media directory")
        return folder

    def _open(self):
        from maix import camera, image

        self._drop_camera()
        index = self.options["resolution"]
        try:
            w, h = SIZES[index]
            self._acquire(npu=False)
            self.primary, self.preview = capture.open_capture(
                camera, image, w, h, bool(self.options["raw"])
            )
            self._base_luma = self.primary.luma()
            for key in ("iso", "wb", "ev"):
                if self.options[key] or (key == "iso" and self.options["shutter"]):
                    self._control(key)
            self.rate_start = time.monotonic()
            self.count = self.fps = 0
        except Exception:
            self._drop_camera()
            raise

    def _drop_camera(self):
        self.frame = None
        for name in ("preview", "primary"):
            ch = getattr(self, name)
            setattr(self, name, None)
            if ch is not None:
                try:
                    ch.close()
                except Exception as exc:
                    self._diag(exc)
        self._base_luma = None
        self._release()

    def _control(self, key):
        from maix import camera

        cam = self.primary
        val = self.options[key]
        if key == "light":
            if val and self.light is None:
                from maix.peripheral import light

                self.light = light.Light()
            if self.light is not None:
                self.light.on() if val else self.light.off()
                if bool(self.light.is_on()) != bool(val):
                    raise RuntimeError("Light unavailable")
        elif key == "ev":
            target = max(1, min(100, self._base_luma + val * 2))
            if cam.luma(target) < 0:
                raise RuntimeError("Brightness unavailable")
        elif key == "wb":
            if not val:
                cam.awb_mode(camera.AwbMode.Auto)
            else:
                gains = [0.077, 0.0, 0.0, 0.042] if val == 1 else [0.058, 0.0, 0.0, 0.057]
                if len(cam.set_wb_gain(gains)) != 4:
                    raise RuntimeError("White balance unavailable")
        elif key in ("iso", "shutter"):
            iso = self.options["iso"]
            shutter = self.options["shutter"]
            if not iso and not shutter:
                cam.exp_mode(camera.AeMode.Auto)
            else:
                # The sensor exposes one manual AE mode, so lock the other
                # channel to its current reading while applying either control.
                us = round(1e6 / shutter) if shutter else cam.exposure()
                gain = iso or cam.iso()
                cam.exp_mode(camera.AeMode.Manual)
                if cam.exposure(us) < 0 or cam.iso(gain) < 0:
                    raise RuntimeError("Exposure unavailable")

    def _option(self, value):
        if self.work or not self.primary:
            return "option", "error"
        key, raw = value.split()
        n = int(raw)
        if n not in OPTIONS.get(key, ()):
            return "option", "error"
        old = self.options[key]
        if n == old:
            return "option", value
        self.options[key] = n
        try:
            if key in ("resolution", "raw"):
                self._open()
            else:
                self._control(key)
        except Exception as exc:
            self._diag(exc)
            self.options[key] = old
            try:
                if key in ("resolution", "raw"):
                    self._open()
                else:
                    self._control(key)
            except Exception:
                self.close()
                return "vision", "error"
            return "option", "error"
        return "option", value

    def _read_full(self):
        from maix import image

        pic = self.primary.read(block_ms=950)
        if pic is None:
            raise OSError("Camera timeout")
        if self.options["stamp"]:
            text = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
            # NV21 is directly consumable by the encoders but has no Maix
            # draw_string implementation. Stamp only a small luma rectangle.
            w, h = pic.width(), pic.height()
            key = (text, w, h)
            if self.stamp_key != key:
                self.stamp_rows = _stamp_rows(*key)
                self.stamp_key = key
            data = _stamped(pic.to_bytes(), self.stamp_rows, w * h * 3 // 2)
            pic = image.from_bytes(w, h, image.Format.FMT_YVU420SP, data)
        return pic

    def _photo(self, receipt=None):
        from maix import image

        folder = self._dir(False)
        if shutil.disk_usage(folder).free < 32 * MB:
            return "space"
        name = datetime.now().strftime("%H%M%S_%f")
        thumbs = folder / ".thumbnail"
        thumbs.mkdir(mode=0o755, exist_ok=True)
        if thumbs.is_symlink():
            raise OSError("Invalid thumbnail directory")
        pic = self._read_full()
        with tempfile.TemporaryDirectory(prefix=".pinea-", dir=folder) as tmp:
            tmp = Path(tmp)
            jpg = tmp / "image.jpg"
            _write(jpg, pic.to_jpeg(94).to_bytes())
            from PIL import Image

            with Image.open(jpg) as full:
                full.draft("RGB", (192, 108))
                pixels = full.convert("RGB").resize((192, 108), Image.Resampling.BILINEAR)
                tiny = image.from_bytes(192, 108, image.Format.FMT_RGB888, pixels.tobytes())
            _write(tmp / "small.jpg", tiny.to_jpeg(84).to_bytes())
            items = [(tmp / "small.jpg", thumbs / (name + ".jpg"))]
            if self.options["raw"]:
                raw = self.primary.read_raw()
                if not raw:
                    raise RuntimeError("RAW unavailable")
                _write(tmp / "image.raw", raw.to_bytes())
                items.append((tmp / "image.raw", folder / (name + ".raw")))
            items.append((jpg, folder / (name + ".jpg")))
            # Record the encoder's own inode before publication. The SDK can
            # check its exact final filename without looking through the album.
            if receipt is not None:
                origin = jpg.stat()
                # Before publication the one-shot agent remembers this exact
                # inode. A crash between link() and the reply never requires
                # a second shutter or a guess based on gallery sorting.
                if hasattr(receipt, "prepare"):
                    receipt.prepare(items[-1][1], origin)
            published = []
            try:
                for src, target in items:
                    _publish(src, target)
                    published.append((src, target))
            except Exception:
                for src, target in published:
                    if target.exists() and target.samefile(src):
                        target.unlink()
                raise
            self.thumb = tiny
            self._rail_thumb = None
        if receipt is not None:
            receipt.append((folder / (name + ".jpg"), origin))
        return "photo"

    def _start(self):
        from maix import video, image

        folder = self._dir(True)
        if shutil.disk_usage(folder).free < (40 if self.roots else 96) * MB:
            return "space"
        self.out = folder / (datetime.now().strftime("%H%M%S_%f") + ".mp4")
        self.work = tempfile.TemporaryDirectory(prefix=".pinea-", dir=folder)
        self.root = Path(self.work.name)
        index = self.options["resolution"]
        w, h = SIZES[index]
        rate = (self.options["bitrate"] or (5, 10, 18)[index]) * 1000000
        self.interval = self.options["interval"]
        self.rawmovie = self.root / "video.mp4"
        self.next_frame = self.start = self.last_check = time.monotonic()
        self.written = 0
        self.mic_failed = False
        try:
            if self.interval:
                self.stream = (self.root / "frames.h264").open("xb")
            self.encoder = video.Encoder(
                "" if self.interval else str(self.rawmovie),
                w,
                h,
                image.Format.FMT_YVU420SP,
                video.VideoType.VIDEO_H264_CBR,
                30,
                30,
                rate,
            )
            if self.options["audio"] and not self.interval:
                try:
                    self._mic_lease = device.acquire("microphone")
                    from maix import audio

                    self.pcm = (self.root / "audio.pcm").open("xb")
                    self.mic = audio.Recorder(sample_rate=48000, channel=1, block=False)
                except Exception as exc:
                    self._diag(exc)
                    self._drop_mic()
                    self.mic_failed = True
        except Exception:
            self._discard()
            raise
        return "muted" if self.mic_failed else "recording"

    def _push(self, now):
        if now - self.last_check >= 1:
            self.last_check = now
            # Reserve enough room for a final stream-copy during audio muxing.
            reserve = (20 if self.roots else 64) * MB + (
                self.rawmovie.stat().st_size if self.mic and self.rawmovie.exists() else 0
            )
            if shutil.disk_usage(self.root).free < reserve:
                return "space"
        if now < self.next_frame:
            return
        encoded = self.encoder.encode(self._read_full())
        if self.mic is not None:
            try:
                pcm = self.mic.record()
                if pcm:
                    self.pcm.write(bytes(pcm))
            except Exception as exc:
                self._diag(exc)
                self._drop_mic()
                self.mic_failed = True
        if self.stream is not None:
            if encoded and encoded.is_valid():
                self.stream.write(bytes(encoded.to_bytes()))
                self.written += 1
                self.next_frame = now + self.interval
        else:
            self.written += 1

    def _drop_mic(self):
        mic, self.mic = self.mic, None
        if mic is not None and hasattr(mic, "close"):
            try:
                mic.close()
            except Exception as exc:
                self._diag(exc)
        del mic
        lease, self._mic_lease = self._mic_lease, None
        if lease is not None:
            device.release(lease)

    def _release_encoder(self):
        self._drop_mic()
        self.encoder = None
        for name in ("pcm", "stream"):
            f = getattr(self, name)
            setattr(self, name, None)
            if f:
                f.close()

    def _discard(self):
        try:
            self._release_encoder()
        finally:
            w, self.work = self.work, None
            if w:
                w.cleanup()

    def _mux(self, args, out):
        try:
            proc = subprocess.run(
                ["/usr/local/bin/ffmpeg", "-nostdin", "-loglevel", "error", *args, str(out)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=45,
            )
            return proc.returncode == 0 and _valid_movie(out)
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _finish(self):
        if not self.work:
            return "error"
        try:
            self._release_encoder()
            result = "video"
            src = self.rawmovie
            if self.interval:
                if not self.written or not self._mux(
                    [
                        "-r",
                        "30",
                        "-f",
                        "h264",
                        "-i",
                        str(self.root / "frames.h264"),
                        "-c:v",
                        "copy",
                    ],
                    src,
                ):
                    return "error"
            if not _valid_movie(src):
                return "error"
            if self.options["audio"] and not self.interval:
                joined = self.root / "audio.mp4"
                audio = self.root / "audio.pcm"
                if (
                    not self.mic_failed
                    and audio.is_file()
                    and audio.stat().st_size > 1024
                    and self._mux(
                        [
                            "-i",
                            str(src),
                            "-f",
                            "s16le",
                            "-ar",
                            "48000",
                            "-ac",
                            "1",
                            "-i",
                            str(audio),
                            # The encoder can buffer its last frames while the microphone
                            # is still collecting PCM. Keep video as master, pad a short
                            # microphone track and trim excess audio at the final PTS.
                            "-map",
                            "0:v:0",
                            "-map",
                            "1:a:0",
                            "-c:v",
                            "copy",
                            "-c:a",
                            "aac",
                            "-af",
                            "apad",
                            "-shortest",
                        ],
                        joined,
                    )
                ):
                    src = joined
                else:
                    result = "partial"
            _publish(src, self.out)
            return result
        finally:
            self._discard()

    def request(self, key, value, *, receipt=None):
        try:
            if key == "model" and value == "camera":
                self.close()
                self.thumb = self.error = None
                self.options = {k: 0 for k in OPTIONS}
                self.options['resolution'] = 1
                self.paused = False
                self._open()
                return "vision", "ready"
            if key == "freeze":
                if not self.work:
                    self.paused = value == "1"
                return
            if key == "option":
                return self._option(value)
            if key == "capture":
                if value == "stop":
                    return "capture", self._finish()
                if self.work or self.paused or not self.primary:
                    return "capture", "busy"
                if value in ("photo", "start"):
                    self.capture_attempted = True
                if value == "photo":
                    return "capture", self._photo() if receipt is None else self._photo(receipt)
                if value == "start":
                    return "capture", self._start()
        except Exception as exc:
            self._diag(exc)
            if key == "model":
                self.close()
            return ("vision" if key == "model" else key), "error"

    def read(self):
        if self.paused or not self.preview:
            return None
        try:
            self.frame = None
            self.frame = self.preview.read(block_ms=520)
            if self.frame is None:
                return None
            now = time.monotonic()
            if self.work:
                try:
                    if self._push(now) == "space":
                        self._finish()
                        return "capture", "space"
                except Exception as exc:
                    self._diag(exc)
                    try:
                        self._finish()
                    except Exception:
                        pass
                    return "capture", "error"
            self.count += 1
            if now - self.rate_start >= 0.7:
                self.fps = round(self.count / (now - self.rate_start))
                self.count = 0
                self.rate_start = now
            return "frame", str(self.fps)
        except Exception as exc:
            self._diag(exc)
            self.close()
            return "vision", "error"

    def media(self, key, w, h, zoom=False):
        pic = self.frame if key == "@camera" else self.thumb if key == "@thumb" else None
        if pic is None:
            return
        # Only the published still shown in the camera rail is immutable.
        rail = key == "@thumb" and (w, h) == (96, 54)
        if rail and self._rail_thumb is not None:
            return self._rail_thumb
        if (pic.width(), pic.height()) != (w, h):
            pic = pic.resize(w, h)
        result = w, h, pic.to_bytes()
        if rail:
            self._rail_thumb = result
        return result

    def close(self):
        try:
            if self.work:
                self._finish()
        except Exception as exc:
            self._diag(exc)
        finally:
            self.thumb = self._rail_thumb = None
            self.stamp_key = self.stamp_rows = None
            if self.light:
                try:
                    self.light.off()
                except Exception as exc:
                    self._diag(exc)
                self.options["light"] = 0
                self.light = None
            self._drop_camera()
