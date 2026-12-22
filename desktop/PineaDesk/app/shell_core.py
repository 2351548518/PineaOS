"""Native desktop fast paths, with a recovery route for older firmware."""

import ctypes as C
import sys
import time

_native = None
_codec = None
graphics = None


def arm_output():
    """Load the display policy before MaixPy, for the system renderer alone."""
    global graphics
    import hashlib, os
    from pathlib import Path

    base = Path("/maixapp/apps/pinea_desk")
    backend = base / "libdisplay24.so"
    state = Path("/run/pineadesk")
    if (
        sys.platform != "linux"
        or sys.argv[1:] != ["--session"]
        or "maix" in sys.modules
        or (state / "strict-display").exists()
    ):
        return
    try:
        if os.getuid() != 0 or backend.resolve(strict=True) != backend:
            return
        for path in (base, backend):
            st = path.stat()
            if st.st_uid or st.st_mode & 0o022:
                return
        if hashlib.sha256(Path("/opt/lib/libax_vo.so").read_bytes()).hexdigest() != (
            "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
        ):
            return
        lib = C.CDLL(str(backend), mode=C.RTLD_GLOBAL)
        lib.pinea_display_idle.argtypes = [C.c_int]
        lib.pinea_window_show.argtypes = [C.c_char_p, C.c_size_t, C.c_int, C.c_int]
        lib.pinea_window_show.restype = C.c_int
        for f in (lib.pinea_stats_open, lib.pinea_window_clear, lib.pinea_stats_sample):
            f.argtypes = []
            f.restype = None
        lib.pinea_display_idle.restype = None
        lib.pinea_stats_open()
        graphics = Graphics(lib, state)
        if not (state / "strict-wm").exists():
            try:
                graphics.wm = WindowManager(lib)
            except (OSError, AttributeError):
                pass
    except (OSError, AttributeError, ValueError):
        graphics = None


class WindowManager:
    """One native frame arbiter per system renderer, using binding generations."""

    enabled = True

    def __init__(self, lib):
        self.bind = lib.pinea_wm_bind
        self.bind.argtypes = [C.c_int]
        self.bind.restype = C.c_uint64
        self.panel = lib.pinea_wm_panel
        self.panel.argtypes = [C.c_uint64, C.c_int, C.c_int]
        self.panel.restype = C.c_int
        self.frame = lib.pinea_wm_frame
        self.frame.argtypes = [C.c_uint64]
        self.frame.restype = C.c_int
        self.pulse = lib.pinea_wm_pulse
        self.pulse.argtypes = []
        self.pulse.restype = None


class Graphics:
    wm = None

    def __init__(self, lib, state):
        self.lib = lib
        self.active = None
        self.rows = 0
        self.pacing = not (state / "strict-vo").exists()
        self.plane = not (state / "strict-plane").exists()

    def idle(self, allowed):
        if self.pacing:
            self.lib.pinea_display_idle(bool(allowed))
            if allowed:
                self.lib.pinea_stats_sample()

    def show(self, pixels, rows):
        self.idle(False)
        if not self.plane:
            return False
        if (
            type(pixels) is bytes
            and len(pixels) == 640 * 480 * 3
            and 1 <= rows <= 480
            and self.lib.pinea_window_show(pixels, len(pixels), rows, pixels is not self.active)
        ):
            self.active = pixels
            self.rows = rows
            return True
        self.clear()
        self.plane = False
        return False

    def clear(self):
        if self.rows:
            self.lib.pinea_window_clear()
            self.rows = 0
            self.active = None


if sys.platform == "linux":
    try:
        _codec = C.CDLL("liblz4.so.1")
        for func in (_codec.LZ4_compress_default, _codec.LZ4_decompress_safe):
            func.argtypes = [C.c_char_p, C.POINTER(C.c_char), C.c_int, C.c_int]
            func.restype = C.c_int
    except (AttributeError, OSError):
        _codec = None


def connect(blitter):
    """Bind the Rust shell to this renderer, never to its SDK children."""
    global _native
    try:
        lib = blitter._lib
        for fn in (lib.pinea_wait_input, lib.pinea_edge):
            fn.argtypes = [C.c_int32] * 4
            fn.restype = C.c_int32
        import navigation

        navigation.native_edge = lib.pinea_edge
        _native = lib
    except (AttributeError, OSError):
        _native = None


def wait(host, ms):
    if _native is None or host.touch_wait_fd is None:
        return False
    # A pending packet is level-triggered. While the gesture owns the UI,
    # companion_tick cannot drain it, so wait on the touchscreen alone.
    paused = host.pressed or host.drag or host.pull or (host.controls and host.controls.busy)
    sensor = None if paused or not host.buddy else host.buddy.sensor
    flags = 0
    if host.pressed or host.drag:
        flags |= 1
    if host.controls and host.controls.moving:
        flags |= 2
    if (host.overlay and host.overlay.busy) or (host.buddy and host.buddy.opened):
        flags |= 4
    if host.buddy and host.buddy.jump > time.monotonic():
        flags |= 16
    if ms == 85 and not flags and not host.wait_lift and not host.confirm and not host.error:
        flags |= 8
        ms = 200
    try:
        peer = sensor.sock.fileno() if sensor else -1
        if _native.pinea_wait_input(host.touch_wait_fd, peer, int(ms), flags) >= 0:
            return True
    except (AttributeError, TypeError, OSError, ValueError):
        pass
    return False


# The cache stores public launcher artwork only. Neither application buffers
# nor a live pet/camera overlay may be passed through freeze().
class ColdImage:
    __slots__ = ("pixels", "meta", "icons")

    def __init__(self, pixels, meta, icons):
        self.pixels, self.meta, self.icons = pixels, meta, icons

    def restore(self):
        from PIL import Image

        img = Image.frombytes("RGB", (640, 480), _decode(self.pixels, 640 * 480 * 3))
        img.info.update(self.meta)
        if self.icons is not None:
            img.info["icons"] = _decode(self.icons, 640 * 265 * 4)
        return img


def _encode(raw):
    # Abort compression as soon as the result would save less than 25%.
    limit = len(raw) * 3 // 4
    target = C.create_string_buffer(limit)
    n = _codec.LZ4_compress_default(raw, target, len(raw), limit)
    if not 0 < n <= limit:
        return None
    return target[:n]


def _fill(raw, buf, capacity):
    return _codec.LZ4_decompress_safe(raw, buf, len(raw), capacity) != capacity


def _decode(raw, size):
    # Use the same single-owner bytes allocator as the Rust blitter. Never
    # publish a short decode. Keep ctypes' checked copy on older installations.
    blit = sys.modules.get("native_blit")
    if getattr(blit, "_BYTES_API", None) is not None:
        return blit._emit(None, _fill, (raw,), (), size)
    buf = C.create_string_buffer(size)
    if _fill(raw, buf, size):
        raise ValueError("Invalid launcher artwork")
    return buf.raw


def freeze(im):
    if (
        _codec is None
        or isinstance(im, ColdImage)
        or getattr(im, "size", None) != (640, 480)
        or im.mode != "RGB"
    ):
        return im
    meta = im.info.copy()
    icons = meta.pop("icons", None)
    if icons is not None:
        if not isinstance(icons, bytes) or len(icons) != 640 * 265 * 4:
            return im
        icons = _encode(icons)
        if icons is None:
            return im
    pixels = _encode(im.tobytes())
    return ColdImage(pixels, meta, icons) if pixels is not None else im
