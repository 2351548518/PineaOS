"""PineaDesk RGB888/BGR888 bridge. Keep the matching .so beside this module.

prepare_* snapshots inputs once. Its returned function emits immutable bytes
for a display backend. CPython renders directly into a fresh bytes allocation.
"""

import ctypes as C
from functools import lru_cache
from math import pi, sin
import os
import struct
import time
from pathlib import Path
import sys
from PIL import Image, ImageDraw

_SIZE = (640, 480)
_BYTES = 640 * 480 * 3
_RGBA_BYTES = 640 * 480 * 4
_HEADER_BYTES = 640 * 122 * 3
_GRID_SIZE = (640, 265)
_GRID_BYTES = 640 * 265 * 4
_WALL_BYTES = 640 * 265 * 3
_PATH = Path(__file__).resolve().parent
_HOST_EXT = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
_HOST_LIB = _PATH / ("libpineadesk_blit_host" + _HOST_EXT)
_BOARD_LIB = _PATH / "libpineadesk_blit.so"


class _Opening(C.Structure):
    _fields_ = [
        (key, C.c_int32) for key in ("x", "y", "cx", "cy", "hw", "hh", "side", "icon_y", "dy")
    ]
    _fields_ += [
        ("flags", C.c_uint32),
        ("tint", C.c_double),
        ("dots", C.c_float),
        ("reveal", C.c_float),
    ]


def _load():
    arm_linux = sys.platform == "linux" and os.uname().machine.lower() in ("aarch64", "arm64")
    lib = C.CDLL(str(_BOARD_LIB if arm_linux else _HOST_LIB))
    lib.pinea_blit_version.argtypes = []
    lib.pinea_blit_version.restype = C.c_uint32
    if lib.pinea_blit_version() != 1:
        raise OSError("Incompatible PineaDesk blit ABI")
    buffers = [C.c_char_p, C.c_char_p, C.POINTER(C.c_char), C.c_size_t]
    lib.pinea_returning.argtypes = buffers + [C.c_size_t] * 4 + [C.c_char_p, C.c_float]
    lib.pinea_paging.argtypes = buffers + [C.c_size_t, C.c_uint32, C.c_uint32, C.c_float]
    lib.pinea_returning.restype = lib.pinea_paging.restype = C.c_int32
    if hasattr(lib, "pinea_paging_header"):
        lib.pinea_paging_header.argtypes = lib.pinea_paging.argtypes + [C.c_char_p, C.c_size_t]
        lib.pinea_paging_header.restype = C.c_int32
    if hasattr(lib, "pinea_paging_layers"):
        lib.pinea_paging_layers.argtypes = lib.pinea_paging.argtypes + [
            C.c_char_p,
            C.c_size_t,
            C.c_char_p,
            C.c_char_p,
            C.c_size_t,
            C.c_char_p,
            C.c_size_t,
        ]
        lib.pinea_paging_layers.restype = C.c_int32
    if hasattr(lib, "pinea_rgb_to_bgr"):  # optional extension to the RGB v1 ABI
        lib.pinea_rgb_to_bgr.argtypes = [C.c_char_p, C.POINTER(C.c_char), C.c_size_t]
        lib.pinea_rgb_to_bgr.restype = C.c_int32
    if hasattr(lib, "pinea_rgba_to_rgb"):
        lib.pinea_rgba_to_rgb.argtypes = [C.c_char_p, C.POINTER(C.c_char), C.c_size_t, C.c_size_t]
        lib.pinea_rgba_to_rgb.restype = C.c_int32
    if hasattr(lib, "pinea_opening"):
        lib.pinea_opening.argtypes = buffers + [C.POINTER(_Opening)]
        lib.pinea_opening.restype = C.c_int32
    if hasattr(lib, "pinea_window_event"):
        lib.pinea_window_event.argtypes = [C.POINTER(C.c_int32), C.c_size_t] + [C.c_int32] * 4
        lib.pinea_window_rows.argtypes = [C.c_int32] * 3
        lib.pinea_window_frame.argtypes = buffers + [C.c_int32]
        for func in (lib.pinea_window_event, lib.pinea_window_rows, lib.pinea_window_frame):
            func.restype = C.c_int32
    if hasattr(lib, "pinea_compose_ui"):
        lib.pinea_compose_ui.argtypes = [
            C.c_char_p,
            C.POINTER(C.c_char),
            C.c_size_t,
            C.c_char_p,
            C.c_size_t,
            C.c_char_p,
            C.c_size_t,
            C.c_size_t,
            C.c_char_p,
            C.c_size_t,
        ]
        lib.pinea_compose_ui.restype = C.c_int32
    return lib


class Window:
    def __init__(self):
        if not hasattr(_lib, "pinea_window_event"):
            raise RuntimeError("Missing native window controller")
        self.state = (C.c_int32 * 13)()
        self.scratch = _scratch()

    def event(self, x, y, down):
        return _lib.pinea_window_event(
            self.state, 13, int(x), int(y), bool(down), time.monotonic_ns() // 1000000
        )

    def rows(self, start, target, elapsed):
        return _lib.pinea_window_rows(start, target, min(500, max(0, int(elapsed))))

    def compose(self, base, panel, rows):
        if (
            not isinstance(base, bytes)
            or not isinstance(panel, bytes)
            or len(base) != _BYTES
            or len(panel) != _BYTES
        ):
            raise ValueError("Invalid window surface")
        if rows <= 0:
            return base
        if rows >= 480:
            return panel
        return _emit(self.scratch, _lib.pinea_window_frame, (base, panel), (int(rows),))


try:
    _lib = _load()
    load_error = ""
except (OSError, AttributeError) as exc:
    _lib = None
    load_error = str(exc)


def available():
    return _lib is not None


def _bytes_api():
    if sys.implementation.name != "cpython":
        return None
    try:
        # PYFUNCTYPE retains the GIL for refcount and allocation operations.
        # Private bindings leave ctypes.pythonapi's shared signatures alone.
        create = C.PYFUNCTYPE(C.c_void_p, C.c_void_p, C.c_ssize_t)(
            ("PyBytes_FromStringAndSize", C.pythonapi)
        )
        data = C.PYFUNCTYPE(C.POINTER(C.c_char), C.c_void_p)(("PyBytes_AsString", C.pythonapi))
        release = C.PYFUNCTYPE(None, C.c_void_p)(("Py_DecRef", C.pythonapi))
        return create, data, release
    except (AttributeError, OSError):
        return None


_BYTES_API = _bytes_api()


def _scratch():
    return C.create_string_buffer(_BYTES) if _BYTES_API is None else None


def _emit(scratch, kernel, sources, params, size=_BYTES):
    if scratch is not None:
        if kernel(*sources, scratch, size, *params):
            raise ValueError("Invalid blit parameters")
        return scratch.raw
    create, data, release = _BYTES_API
    # A NULL source gives a private, uninitialized CPython bytes allocation.
    # Only the native writer gets its address. Success means it filled all
    # size bytes. Publish a Python reference after that, never on error.
    ref = create(None, size)
    try:
        if kernel(*sources, data(ref), size, *params):
            raise ValueError("Invalid blit parameters")
        return C.cast(ref, C.py_object).value
    finally:
        release(ref)


@lru_cache(maxsize=4)
def _patch(spans):
    # Only synthetic pet and activity art. Keep neither application pixels
    # nor a captured screen in this bounded cache.
    return b"".join(struct.pack("<II", offset, len(run)) + run for offset, run in spans)


def compose_ui(data, header=None, pet=None, bar=()):
    """One output allocation, no Python loop per run. None selects software fallback."""
    kernel = getattr(_lib, "pinea_compose_ui", None)
    if kernel is None or not isinstance(data, bytes):
        return None
    size = len(data)
    if size not in (_BYTES, _RGBA_BYTES):
        raise ValueError("Invalid UI base")
    if header is not None and (
        size != _BYTES or not isinstance(header, bytes) or len(header) != _HEADER_BYTES
    ):
        raise ValueError("Invalid UI header")
    origin, spans = pet if pet is not None else (0, ())
    if not isinstance(origin, int) or not 0 <= origin <= size:
        raise ValueError("Invalid pet origin")
    sprite = _patch(spans) if spans else b""
    capsule = _patch(bar) if bar else b""
    if not (header or sprite or capsule):
        return data
    scratch = C.create_string_buffer(size) if _BYTES_API is None else None
    return _emit(
        scratch,
        kernel,
        (data,),
        (
            header,
            _HEADER_BYTES if header is not None else 0,
            sprite,
            len(sprite),
            origin,
            capsule,
            len(capsule),
        ),
        size,
    )


def _rgb(src):
    if isinstance(src, bytes) and len(src) == _BYTES:
        return src
    if isinstance(src, Image.Image) and src.size == _SIZE and src.mode == "RGB":
        return src.tobytes()
    raise ValueError("Expected 640x480 RGB PIL.Image or 921600 packed RGB bytes")


def rgb_to_bgr(src):
    """Convert packed RGB888 to BGR888. A second call reverses the conversion."""
    if isinstance(src, Image.Image) and src.size == _SIZE and src.mode == "RGB":
        # Pack directly from Pillow's internal pixels, without an RGB temporary.
        return src.tobytes("raw", "BGR")
    source = _rgb(src)
    if not hasattr(_lib, "pinea_rgb_to_bgr"):
        return Image.frombytes("RGB", _SIZE, source).tobytes("raw", "BGR")
    return _emit(_scratch(), _lib.pinea_rgb_to_bgr, (source,), ())


def rgba_to_rgb(src: bytes) -> bytes:
    """Discard alpha from one packed 640x480 RGBA8888 frame without blending."""
    if not isinstance(src, bytes) or len(src) != _RGBA_BYTES:
        raise ValueError("Expected 640x480 packed RGBA bytes")
    if not hasattr(_lib, "pinea_rgba_to_rgb"):
        return Image.frombytes("RGBA", _SIZE, src).convert("RGB").tobytes()
    return _emit(_scratch(), _lib.pinea_rgba_to_rgb, (src,), (_RGBA_BYTES,))


def _frames(first, second, output):
    if output not in ("RGB", "BGR"):
        raise ValueError("output must be 'RGB' or 'BGR'")
    if not available():
        raise RuntimeError(load_error)
    # Resampling and blending commute with the red/blue channel permutation.
    # Convert inputs once. All frames including endpoints use display order.
    pack = rgb_to_bgr if output == "BGR" else _rgb
    return pack(first), pack(second), _scratch()


def _smooth(value):
    t = min(1.0, max(0.0, value))
    return t * t * (3 - 2 * t)


def prepare_opening(home, loading, center=None):
    """Expand a launcher icon into its loading card. Emit immutable RGB888 frames."""
    if not hasattr(_lib, "pinea_opening"):
        raise RuntimeError(load_error or "Opening requires the matching PineaDesk blit library")
    a, b, out = _frames(home, loading, "RGB")
    x, y = center if center is not None else (320, 240)
    x, y = max(0, min(639, round(x))), max(0, min(479, round(y)))
    clear_tile = int(center is not None)

    def frame(p):
        if p <= 0:
            return a
        if p >= 1:
            return b
        move = 1 - (1 - p) ** 3
        expand = _smooth(p / 0.87)
        reveal = _smooth((p - 0.40) / 0.49)
        cx = round(x + (320 - x) * move)
        cy = round(y + 16 + (193 - y) * move)
        geometry = _Opening(
            x,
            y,
            cx,
            cy,
            round(71 + 229 * expand),
            round(62 + 77 * expand),
            round(64 + 12 * expand + 16 * sin(pi * p) ** 2),
            cy - round(16 + 67 * expand),
            round((1 - reveal) * 10),
            clear_tile | (2 if expand >= 1 else 0),
            _smooth((p - 0.10) / 0.77),
            _smooth((p - 0.62) / 0.25),
            reveal,
        )
        return _emit(out, _lib.pinea_opening, (a, b), (C.byref(geometry),))

    return frame


@lru_cache(maxsize=33)
def _insets(radius):
    """32 scanlines of corner geometry, no camera or application contents."""
    if radius < 2:
        return bytes(32)
    side = radius * 2
    corner = Image.new("L", (side, side))
    ImageDraw.Draw(corner).ellipse((0, 0, side - 1, side - 1), fill=255)
    pixels = corner.tobytes()
    return bytes(pixels.index(255, i * side) - i * side for i in range(radius)) + bytes(32 - radius)


def prepare_returning(last, home, center=None, *, output="RGB"):
    """Snapshot one app and desktop. Call the resulting function serially."""
    a, b, out = _frames(last, home, output)
    x, y = center if center is not None else (320, 240)
    x, y = max(0, min(639, round(x))), max(0, min(479, round(y)))

    def frame(p):
        if p <= 0:
            return a
        if p >= 1:
            return b
        amount = _smooth(1 - (1 - p) ** 1.5)
        w = round(640 - 560 * amount)
        h = round(w * 0.75)
        cx = round(320 + (x - 320) * amount)
        cy = round(240 + (y - 240) * amount)
        left = max(0, min(640 - w, cx - w // 2))
        top = max(0, min(480 - h, cy - h // 2))
        alpha = _smooth((amount - 0.46) / 0.54)
        corners = _insets(min(h // 3, round(32 * amount)))
        return _emit(out, _lib.pinea_returning, (a, b), (left, top, w, h, corners, alpha))

    return frame


def _paging_layers(layers, output):
    if (
        not isinstance(layers, (tuple, list))
        or len(layers) != 3
        or not all(
            isinstance(data, bytes) and len(data) == size
            for data, size in zip(layers, (_GRID_BYTES, _GRID_BYTES, _WALL_BYTES))
        )
    ):
        raise ValueError(
            "Expected 640x265 packed RGBA, RGBA, RGB bytes for the icon layers and wallpaper"
        )
    if not hasattr(_lib, "pinea_paging_layers"):
        raise RuntimeError(load_error or "Missing fixed-wallpaper compositor")
    old, new, wall = layers
    if output == "BGR":
        old = Image.frombytes("RGBA", _GRID_SIZE, old).tobytes("raw", "BGRA")
        new = Image.frombytes("RGBA", _GRID_SIZE, new).tobytes("raw", "BGRA")
        wall = Image.frombytes("RGB", _GRID_SIZE, wall).tobytes("raw", "BGR")
    return old, new, _GRID_BYTES, wall, _WALL_BYTES


def prepare_paging(old, new, direction, *, output="RGB", header=None, layers=None):
    """Slide left for positive direction. Optional 640x122 fixed RGB header.

    With layers=(old_rgba, new_rgba, wallpaper_rgb), shift straight-alpha
    640x265 grids over the fixed wallpaper. Use complete pages at endpoints.
    """
    if header is not None and (not isinstance(header, bytes) or len(header) != _HEADER_BYTES):
        raise ValueError("Expected 640x122 packed RGB bytes for the fixed header")
    if layers is not None:
        grids = _paging_layers(layers, output)
    a, b, out = _frames(old, new, output)
    forward = direction > 0
    kernel = _lib.pinea_paging
    extra = ()
    if header is not None and output == "BGR":
        header = Image.frombytes("RGB", (640, 122), header).tobytes("raw", "BGR")
    if layers is not None:
        kernel = _lib.pinea_paging_layers
        extra = (header, _HEADER_BYTES if header is not None else 0, *grids)
    elif header is not None:
        if hasattr(_lib, "pinea_paging_header"):
            kernel = _lib.pinea_paging_header
            extra = (header, _HEADER_BYTES)
        else:
            # Old v1 library. Snapshot the fixed banner once, not once per frame.
            a = b"".join((header, memoryview(a)[_HEADER_BYTES:]))
            b = b"".join((header, memoryview(b)[_HEADER_BYTES:]))

    def frame(p):
        if header is None or not extra:
            if p <= 0:
                return a
            if p >= 1:
                return b
        t = _smooth(p)
        return _emit(out, kernel, (a, b), (round(640 * t), forward, t >= 0.5, t, *extra))

    return frame


def returning(last, home, center, progress):
    """Single-frame PIL interface. For rendering loops use prepare_returning."""
    return Image.frombytes("RGB", _SIZE, prepare_returning(last, home, center)(progress))


def paging(old, new, direction, progress):
    """Single-frame PIL interface. For rendering loops use prepare_paging."""
    return Image.frombytes("RGB", _SIZE, prepare_paging(old, new, direction)(progress))
