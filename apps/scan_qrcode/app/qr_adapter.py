"""MaixCAM2 scan bridge. No scan history, filesystem writes, network or logging.

Only geometry and byte counts cross the live frame boundary. Continuous
UART is a separate foreground-only consent with a hard time limit.
"""

from itertools import islice
import struct
import time

_MODES = {"bar": 0x05, "qr": 0x06, "tag": 0x07}
_BAR_ROI = (107, 171, 426, 137)


def _clip(value, limit):
    return min(limit, max(0, int(value)))


def _target(obj, mode):
    # Coordinates returned to Rust and the UART protocol use the sensor's
    # 640x480 space, even when detection runs on a reduced frame.
    scale = {"bar": 1, "qr": 2, "tag": 4}[mode]
    x, y = _clip(obj.x() * scale, 639), _clip(obj.y() * scale, 479)
    try:
        corners = list(islice(obj.corners(), 4))
        if len(corners) != 4:
            raise ValueError()
        points = [(_clip(a * scale, 639), _clip(b * scale, 479)) for a, b in corners]
    except (AttributeError, ValueError, TypeError):
        x2 = _clip(x + obj.w() * scale, 639)
        y2 = _clip(y + obj.h() * scale, 479)
        points = [(x, y), (x2, y), (x2, y2), (x, y2)]
    if mode == "tag":
        w, h = _clip(obj.w() * scale, 640), _clip(obj.h() * scale, 480)
        family, ident = int(obj.family()), int(obj.id())
        cx, cy = _clip(obj.cx() * scale, 639), _clip(obj.cy() * scale, 479)
        raw = struct.pack("<BHHHHH", family, ident, x, y, w, h)
        text = (
            f"TAG36H11  ·  ID {ident}\n家族编号 {family}\n中心 ({cx}, {cy})"
            f"\n左上 ({x}, {y})\n尺寸 {w} × {h}"
        )
        eligible = True
    else:
        payload = obj.payload()
        raw = payload if isinstance(payload, bytes) else payload.encode("utf-8")
        if not 0 < len(raw) <= 4096:
            return None
        decoded = raw.decode("utf-8", "replace")
        # Never silently send control bytes, undecodable data or a truncated value.
        eligible = decoded.isprintable() and "\ufffd" not in decoded and len(raw) <= 1024
        text = "".join(ch if ch.isprintable() else "�" for ch in decoded)
    row = str(len(raw)) + " " + " ".join(f"{a} {b}" for a, b in points)
    return row, raw, text, eligible


class QrAdapter:
    def __init__(self):
        self._camera = self._image = self._frame = self._mode = None
        self._sequence = 0
        self._hits = []
        self._locked = False
        self._revealed = None
        self._spent = set()
        self._empty = 0
        self._seen = set()
        self._until = 0

    def _clear(self):
        self._seen.clear()
        self._until = 0
        self._frame = None
        self._hits.clear()
        self._locked = False
        self._revealed = None
        self._spent.clear()
        self._empty = 0

    def _release(self):
        self._seen.clear()
        self._until = 0
        self._image = self._frame = None
        cam, self._camera = self._camera, None
        if cam is not None:
            try:
                cam.close()
            except Exception:
                pass
        lease, self._camera_lease = getattr(self, "_camera_lease", None), None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)

    def close(self):
        self._release()
        self._clear()
        self._mode = None

    def _pick(self, value):
        if not isinstance(value, str) or len(value) > 32:
            return None
        for index in range(len(self._hits)):
            if value == f"{self._sequence} {index}":
                return index
        return None

    @staticmethod
    def _uart():
        try:
            from maix import app

            return app.get_sys_config_kv("comm", "method").strip().lower() == "uart"
        except Exception:
            return False

    def _report(self, index):
        if index != self._revealed or index in self._spent or not self._hits[index][3]:
            return "qr_sent", "blocked"
        # Consume the consent even if the driver fails. A second touch must
        # never replay a packet when an external device may have received it.
        self._spent.add(index)
        return self._send(index)

    def _send(self, index):
        if not self._uart():
            return "qr_sent", "blocked"
        try:
            from maix import comm

            port = comm.CommProtocol()
            try:
                status = port.report(_MODES[self._mode], self._hits[index][1])
                return "qr_sent", "ok" if status is None or int(status) == 0 else "error"
            finally:
                if hasattr(port, "close"):
                    port.close()
        except Exception:
            return "qr_sent", "error"

    def _continuous(self):
        self._spent.clear()
        for i, (_, raw, _, eligible) in enumerate(self._hits):
            if not eligible:
                continue
            # Moving a tag changes its position, not its identity.
            identity = raw[:3] if self._mode == "tag" else raw
            self._spent.add(i)
            if identity in self._seen:
                continue
            if len(self._seen) >= 128 or time.monotonic() >= self._until:
                return False
            self._seen.add(identity)
            if self._send(i) != ("qr_sent", "ok"):
                return False
        return True

    def request(self, key, value):
        if key == "qr_stop":
            self.close()
            return "qr_state", "off"
        if key in ("qr_start", "qr_mode", "qr_stream"):
            if value not in _MODES or (key == "qr_mode" and self._camera is None):
                self.close()
                return "qr_state", "error"
            self._clear()
            if key == "qr_stream":
                if self._camera is not None or not self._uart():
                    self.close()
                    return "qr_state", "uart_off"
                self._until = time.monotonic() + 90
            try:
                if self._camera is None:
                    from pinea_hal import device

                    self._camera_lease = device.acquire("camera")
                    from maix import camera, image

                    self._image = image
                    self._camera = camera.Camera(640, 480, image.Format.FMT_RGB888)
                self._mode = value
                return "qr_state", "on"
            except Exception:
                self.close()
                return "qr_state", "error"
        if key == "qr_hide":
            self._revealed = None
            return None
        index = self._pick(value)
        if index is None:
            return "qr_state", "stale"
        if key == "qr_lock" and self._camera is not None:
            self._release()
            self._locked = True
            return "qr_state", "locked"
        if not self._locked:
            return "qr_state", "stale"
        if key == "qr_view":
            self._revealed = index
            _, _, text, eligible = self._hits[index]
            send = eligible and index not in self._spent and self._uart()
            return "qr_text", ("1\n" if send else "0\n") + text
        if key == "qr_confirm_uart":
            return self._report(index)
        return None

    def read(self):
        if self._camera is None:
            return None
        if self._until and (time.monotonic() >= self._until or not self._uart()):
            self.close()
            return "qr_state", "uart_off"
        try:
            self._frame = None
            img = self._camera.read()
            if img is None:
                self._empty += 1
                if self._empty > 48:
                    raise RuntimeError()
                return None
            self._empty = 0
            self._hits.clear()
            if self._mode == "qr":
                small = img.resize(320, 240)
                found = small.find_qrcodes()
            elif self._mode == "tag":
                small = img.resize(160, 120)
                found = small.find_apriltags(
                    [1, 1, 159, 119], self._image.ApriltagFamilies.TAG36H11
                )
            else:
                found = img.find_barcodes(list(_BAR_ROI))
            for obj in islice(found, 8):
                try:
                    target = _target(obj, self._mode)
                except (
                    TypeError,
                    AttributeError,
                    ValueError,
                    UnicodeError,
                    struct.error,
                    OverflowError,
                ):
                    continue
                if target is not None:
                    self._hits.append(target)
            if self._until and not self._continuous():
                self.close()
                return "qr_state", "uart_off"
            self._frame = img
            self._sequence += 1
            rows = [f"{self._mode} {self._sequence}"]
            rows.extend(hit[0] for hit in self._hits)
            return "frame", "\n".join(rows)
        except Exception:
            self.close()
            return "qr_state", "error"

    def media(self, path, w, h, zoom=False):
        if path != "@camera" or not self._frame or not (1 <= w <= 640 and 1 <= h <= 480):
            return None
        try:
            raw = self._frame.resize(w, h).to_bytes()
            if len(raw) == w * h * 3:
                return w, h, raw if isinstance(raw, bytes) else bytes(raw)
        except Exception:
            pass
        return None
