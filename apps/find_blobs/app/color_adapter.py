"""Local MaixPy find_blobs bridge. Coordinate reports require per-session consent."""

from itertools import islice
import os
from pathlib import Path
import stat
import tempfile
import struct
import time

from pinea_vision import VisionAdapter

DEFAULT = (0, 100, 25, 127, 10, 127)
CONFIG = Path("/root/.pineadesk/find_blobs/lab.txt")


def parse_lab(fields):
    if len(fields) != 6 or any(len(field) > 4 for field in fields):
        raise ValueError()
    values = tuple(map(int, fields))
    for i in (0, 2, 4):
        lo, hi = (0, 100) if i == 0 else (-128, 127)
        if not lo <= values[i] <= values[i + 1] <= hi:
            raise ValueError()
    return values


def _small_file(st):
    return (
        stat.S_ISREG(st.st_mode)
        and st.st_nlink == 1
        and st.st_size <= 64
        and (os.name != "posix" or (st.st_uid == os.geteuid() and not st.st_mode & 0o022))
    )


def _load(path):
    try:
        if path.resolve() != path or not _small_file(path.lstat()):
            return DEFAULT
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not _small_file(os.fstat(stream.fileno())):
                return DEFAULT
            text = stream.read(65).decode("ascii")
            if len(text) <= 64:
                return parse_lab(text.split())
    except (OSError, ValueError, RuntimeError):
        pass
    return DEFAULT


def _save(path, values):
    if not path.is_absolute() or path.parent.resolve() != path.parent:
        raise ValueError()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    s = path.parent.stat()
    if os.name == "posix" and (s.st_uid != os.geteuid() or s.st_mode & 0o022):
        raise ValueError()
    if os.path.lexists(path) and not _small_file(path.lstat()):
        raise ValueError()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((" ".join(map(str, values)) + "\n").encode("ascii"))
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


class ColorAdapter(VisionAdapter):
    def __init__(self, config=CONFIG):
        super().__init__()
        self._source = None
        self._config = Path(config)
        self.values = DEFAULT
        self.binary = False
        self._port = None
        self._next_report = 0.0
        self._report_failure = None

    def _stop_uart(self):
        port, self._port = self._port, None
        if port is not None and hasattr(port, "close"):
            try:
                port.close()
            except Exception:
                return False
        return True

    def _uart(self, value):
        if value == "off":
            return "color_uart", "off" if self._stop_uart() else "error"
        if value != "on" or self._paused or self._camera is None:
            return "color_uart", "disabled"
        if self._port is not None:
            return "color_uart", "on"
        try:
            from maix import app, comm

            if app.get_sys_config_kv("comm", "method", "", False).strip().lower() != "uart":
                return "color_uart", "disabled"
            self._port = comm.CommProtocol()
            self._next_report = 0.0
            return "color_uart", "on"
        except Exception:
            self._stop_uart()
            return "color_uart", "error"

    @staticmethod
    def _packet(blob):
        # Use only the rotated rectangle provided by Maix. Corners can lie
        # outside the sensor image, so retaining the signed coordinates matters.
        # The installed MaixCAM2 SDK exposes mini_corners; older bindings
        # spell it min_corners. corners() returns contour samples instead.
        vertices = getattr(blob, "mini_corners", None) or getattr(blob, "min_corners")
        corners = list(vertices())
        if len(corners) == 4:
            points = [int(v) for pair in corners for v in pair]
        elif len(corners) == 8:
            points = list(map(int, corners))
        else:
            raise ValueError()
        return struct.pack("<8h", *points)

    def _report(self, primary):
        if self._port is None or self._paused:
            return
        now = time.monotonic()
        if now < self._next_report:
            return
        self._next_report = now + 0.1
        try:
            payload = self._packet(primary)
        except Exception:
            self._stop_uart()
            self._report_failure = "corners"
            return
        try:
            status = self._port.report(0x08, payload)
            if status is not None and int(status) != 0:
                raise OSError()
        except Exception:
            self._stop_uart()
            self._report_failure = "error"

    def close(self):
        self._stop_uart()
        self._report_failure = None
        self._source = None
        super().close()

    def _fail(self, exc):
        self._diagnose(exc)
        self.close()
        return "color", "error"

    def request(self, key, value):
        if key == "color_open":
            self.close()
            self.error = None
            self.binary = False
            self.values = _load(self._config)
            try:
                self._acquire(npu=False)
                from maix import camera, image

                self._image = image
                self._camera = camera.Camera(320, 240, image.Format.FMT_RGB888)
                return "color", " ".join(map(str, self.values))
            except Exception as exc:
                return self._fail(exc)
        if key == "color_uart":
            return self._uart(value)
        if self._camera is None:
            return None
        if key == "freeze":
            if value == "1":
                self._stop_uart()
            return super().request(key, value)
        if key == "color_set":
            try:
                fields = value.split()
                if len(fields) != 7 or fields[0] not in ("0", "1"):
                    raise ValueError()
                self.values = parse_lab(fields[1:])
                self.binary = fields[0] == "1"
            except (ValueError, AttributeError):
                return "color_note", "invalid"
            if self._paused and self._source is not None:
                try:
                    return "color_preview", self._analyze()
                except Exception as exc:
                    return self._fail(exc)
            return None
        if key == "color_pick":
            try:
                x, y = map(int, value.split())
                if self._source is None or not (0 <= x < 320 and 0 <= y < 240):
                    raise ValueError()
                rgb = list(self._source.get_pixel(x, y, True))
                sample = self._source.get_statistics(roi=[x, y, 1, 1])
                lab = [sample.l_mean(), sample.a_mean(), sample.b_mean()]
                if len(rgb) != 3:
                    raise ValueError()
                return "color_pixel", " ".join(str(int(n)) for n in rgb + lab)
            except Exception:
                return "color_note", "pixel"
        if key == "color_save":
            try:
                _save(self._config, self.values)
                return "color_note", "saved"
            except (OSError, RuntimeError, ValueError):
                return "color_note", "save_error"
        return None

    def _analyze(self):
        image = self._source
        lab = [list(self.values)]
        found = image.find_blobs(
            lab,
            x_stride=2,
            y_stride=2,
            area_threshold=60,
            pixels_threshold=40,
            merge=True,
            margin=2,
        )
        rows = []
        primary = None
        largest = -1
        for b in islice(found, 32):
            x, y, w, h = b.rect()
            rows.append([int(n) for n in (x, y, w, h, b.cx(), b.cy(), b.pixels())])
            if rows[-1][6] > largest:
                primary, largest = b, rows[-1][6]
        rows.sort(key=lambda r: -r[6])
        if primary is not None:
            self._report(primary)
        # Keep the unmodified frame for point sampling and threshold changes
        # while frozen. No copy is needed in the default colour preview.
        self._frame = image.binary(lab, copy=True) if self.binary else image
        return "\n".join(" ".join(map(str, row)) for row in rows[:12])

    def read(self):
        if self._paused or self._camera is None:
            return None
        self._source = self._frame = None
        try:
            self._source = self._camera.read()
            if self._source is None:
                return None
            result = self._analyze()
            if self._report_failure:
                reason, self._report_failure = self._report_failure, None
                return "color_uart", reason
            return "frame", result
        except Exception as exc:
            return self._fail(exc)
