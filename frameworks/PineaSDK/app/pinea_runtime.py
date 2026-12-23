"""Load one independently built ARM64 page. All touch coordinates are logical pixels."""

import ctypes as C
import functools
import importlib.util
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent.parent
FONT = "/maixapp/share/font/SourceHanSansCN-Regular.otf"
# Managed clients advertise this capability to the desktop before requesting
# the first input packet. The library ABI already defines op 4 (Event::Back).
BACK_INPUT = 1
_DRAG = frozenset(("self_learn_tracker", "mouse"))
DRIVERS = {
    "camera": ("capture", "CaptureAdapter"),
    "classifier": ("object", "ObjectAdapter"),
    "detector": ("object", "ObjectAdapter"),
    "find_blobs": ("color", "ColorAdapter"),
    "line_tracking": ("color", "ColorAdapter"),
    "tracker_counter": ("object", "ObjectAdapter"),
    "yoloworld": ("object", "ObjectAdapter"),
    "self_learn_tracker": ("learning", "LearningAdapter"),
    "self_learn_classifier": ("learning", "LearningAdapter"),
    "face_landmarks": ("face", "FaceAdapter"),
    "face_emotion": ("face", "FaceAdapter"),
    "gesture_classifier": ("gesture", "GestureAdapter"),
    "scan_qrcode": ("qr", "QrAdapter"),
    "settings": ("settings", "SettingsAdapter"),
    "photos": ("gallery", "GalleryAdapter"),
    "imu_ahrs": ("imu", "ImuAdapter"),
    "benchmark": ("benchmark", "BenchmarkAdapter"),
}
DRIVERS.update(
    {
        "app_store": ("service", "ServiceAdapter"),
        "desktop_monitor": ("monitor", "MonitorAdapter"),
        "face_recognizer": ("sensor", "SensorAdapter"),
        "face_tracking": ("sensor", "SensorAdapter"),
        "http_file_browser": ("browser", "BrowserAdapter"),
        "image_generation": ("model", "ModelAdapter"),
        "local_chat": ("model", "ModelAdapter"),
        "local_vlm": ("model", "ModelAdapter"),
        "maixhub": ("service", "ServiceAdapter"),
        "map_ocr_cam2": ("model", "ModelAdapter"),
        "map_omni_cam2": ("model", "ModelAdapter"),
        "map_vision_cam2": ("model", "ModelAdapter"),
        "map_voxcpm_cam2": ("model", "ModelAdapter"),
        "modelbest_update": ("service", "ServiceAdapter"),
        "mouse": ("sensor", "SensorAdapter"),
        "picoclaw": ("service", "ServiceAdapter"),
        "rtmp_live": ("stream", "StreamAdapter"),
        "rtsp_stream": ("stream", "StreamAdapter"),
        "speech": ("model", "ModelAdapter"),
        "thermal_camera": ("sensor", "SensorAdapter"),
        "thermal160_camera": ("sensor", "SensorAdapter"),
        "thermal256_camera": ("sensor", "SensorAdapter"),
        "thermal256_night_vision": ("sensor", "SensorAdapter"),
        "tof_camera": ("sensor", "SensorAdapter"),
        "usb_hand_ctrl": ("sensor", "SensorAdapter"),
        "usb_pose_mario": ("sensor", "SensorAdapter"),
        "webrtc_stream": ("stream", "StreamAdapter"),
    }
)
VISION = frozenset(
    (
        "mono_depth_estimation",
        "human_pose",
        "human_pose_classifier",
        "yolo11_seg",
        "yolo_obb",
        "ocr",
        "hand_landmarks",
    )
)
CLIENTS = VISION | (DRIVERS.keys() - {"settings", "photos"})
CAMERAS = frozenset(
    [
        "mono_depth_estimation",
        "human_pose",
        "human_pose_classifier",
        "yolo11_seg",
        "yolo_obb",
        "ocr",
        "hand_landmarks",
        "face_landmarks",
        "face_emotion",
        "gesture_classifier",
        "tracker_counter",
        "yoloworld",
        "self_learn_tracker",
        "self_learn_classifier",
        "camera",
        "classifier",
        "detector",
        "find_blobs",
        "line_tracking",
        "face_recognizer",
        "face_tracking",
        "usb_hand_ctrl",
        "usb_pose_mario",
    ]
)
P, I, Z = C.c_void_p, C.c_int32, C.c_size_t


class Bitmap(C.Structure):
    _fields_ = [("data", P), ("size", Z), ("width", I), ("height", I)]


Raster = C.CFUNCTYPE(I, I, P, Z, I, I, C.POINTER(Bitmap))


class _Reply(C.Structure):
    _fields_ = [("data", P), ("size", Z)]


@functools.lru_cache(1)
def native_host():
    """Optional ABI 59 lifecycle, raster, navigation and scheduling for ABI 16 pages."""
    try:
        lib = C.CDLL(str(ROOT / "sdk" / "libpinea_host59.so"))
        lib.ph_abi.argtypes, lib.ph_abi.restype = [], C.c_uint32
        if lib.ph_abi() != 59:
            return None
        for name, args, ret in (
            ("ph_open", [C.POINTER(P), P, Z, C.POINTER(P)], P),
            ("ph_close", [P], None),
            ("ph_frame", [P, Raster, I, C.POINTER(C.c_uint64)], P),
            ("ph_event", [P, I, I, I, I, I, C.c_uint64, P, Z, C.POINTER(_Reply)], I),
            ("ph_contact", [P, I, I, I, I, C.c_uint64, C.POINTER(I)], I),
            ("ph_wait", [P, C.c_uint32], I),
        ):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, ret
        if hasattr(lib, "ph_load"):
            lib.ph_load.argtypes = [C.c_char_p, C.c_char_p, Z, C.POINTER(P)]
            lib.ph_load.restype = P
        return lib
    except (AttributeError, OSError):
        return None


def _methods(lib):
    # The Application keeps the library alive until ph_close has returned.
    names = (
        "pd_start",
        "pd_event",
        "pd_frame",
        "pd_close",
        "pd_settings_label",
        "pd_settings_idle",
    )
    return (P * 6)(*(C.cast(getattr(lib, n, None), P).value for n in names))


def _lib(path):
    lib = C.CDLL(str(path))
    for fn, args, result in [
        ("pd_abi", [], C.c_uint32),
        ("pd_start", [P, Z], P),
        ("pd_frame", [P, Raster], P),
        ("pd_close", [P], None),
        ("pd_event", [P, I, I, I, I, I, C.c_uint64, P, Z, C.POINTER(P)], C.c_ssize_t),
    ]:
        f = getattr(lib, fn)
        f.argtypes, f.restype = args, result
    if lib.pd_abi() != 16:
        raise RuntimeError("Incompatible PineaSDK library")
    return lib


def _adapter_module(key, path):
    spec = importlib.util.spec_from_file_location(key, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@functools.lru_cache(1)
def _settings_class(path, identity):
    # Retain code only. Each visit gets a new instance, including independent
    # confirmation state, network credentials, and background worker lifetime.
    return _adapter_module("settings_adapter", path).SettingsAdapter


def _driver(name, screen):
    if name in VISION:
        from pinea_vision import VisionAdapter

        return VisionAdapter()
    stem, cls = DRIVERS[name]
    key = stem + "_adapter"
    path = ROOT / name / (key + ".py")
    if name == "settings":
        st = path.stat()
        return _settings_class(path, (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size))()
    mod = _adapter_module(key, path)
    return getattr(mod, cls)(**({"display": screen} if name == "benchmark" else {}))


@functools.lru_cache(10)
def _font(size):
    from PIL import ImageFont

    return ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.BASIC)


@functools.lru_cache(16)
def _atlas(size):
    # Pre-rasterise the small shared alphabet once. Keep the baseline stable
    # as the values change. Never put names or user content in this cache.
    from PIL import Image, ImageDraw

    font = _font(size)
    alphabet = "0123456789.-+:° ℃ms%/"
    left, top, right, bottom = font.getbbox(alphabet)
    atlas = {}
    for ch in alphabet:
        glyph = Image.new("L", (max(1, round(font.getlength(ch))), bottom - top))
        ImageDraw.Draw(glyph).text((0, -top), ch, font=font, fill=255)
        atlas[ch] = glyph
    return atlas, bottom - top


def _label(s, w, size):
    if (
        s
        and len(s) <= 20
        and s[0] in "0123456789-+"
        and all(ch in "0123456789.-+:° ℃ms%/" for ch in s)
    ):
        from PIL import Image

        atlas, h = _atlas(size)
        glyphs = [atlas[ch] for ch in s]
        width = sum(g.width for g in glyphs)
        if width <= w:
            strip = Image.new("L", (width, h))
            offset = 0
            for g in glyphs:
                strip.paste(g, (offset, 0))
                offset += g.width
            return width, h, strip.tobytes()
    font = _font(size)
    s = s[:144]
    mask = font.getmask(s, mode="L")
    if mask.size[0] > w:
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (hi + lo + 1) // 2
            if font.getlength(s[:mid] + "…") <= w:
                lo = mid
            else:
                hi = mid - 1
        mask = font.getmask(s[:lo] + "…", mode="L")
    return (*mask.size, bytes(mask))


_CHROME = frozenset(s.encode() for s in ("暂停", "继续", "文字识别", "pp_ocr", "重试"))


def _stamp(key, width, height):
    # The descriptor borrows raw's storage. Keep both together in the same
    # per-page LRU entry so a cache hit needs neither decoding nor a new cast.
    w, h, raw = _label(key.decode(), width, height)
    return raw, Bitmap(C.cast(raw, P), len(raw), w, h)


def _settings_stamp(lookup, key, width, height):
    bitmap = Bitmap()
    # Only the four numeric styles may need a composed mask. The outer
    # per-page LRU holds its storage until eviction or page.close().
    size = width * height if (width, height) in ((184, 16), (256, 19), (136, 26), (117, 22)) else 0
    storage = C.create_string_buffer(size) if size and key[:1] in b"-0123456789" else None
    result = lookup(key, len(key), width, height, C.byref(bitmap), storage, size if storage else 0)
    if result == 2:
        return storage, bitmap
    if result == 1:
        # Bitmap storage is in the read-only section of this page's library.
        return lookup, bitmap
    return _stamp(key, width, height)


def _standalone_edge(x, y, dx, dy):
    if abs(dy) * 4 >= abs(dx) * 5 and y >= 456 and dy <= -58:
        return "home"
    if abs(dx) * 4 >= abs(dy) * 5 and ((x < 22 and dx >= 60) or (x >= 618 and dx <= -60)):
        return "back"


def _rim(x, y):
    return x < 22 or x >= 618 or y < 24 or y >= 456


class Application:
    window = None  # ABI 16 and injected test clients can run without the host.

    def __init__(self, name, screen=None, adapter=None):
        if name not in DRIVERS and name not in VISION:
            raise ValueError("Unknown application")
        self.name, self.screen = name, screen
        path = ROOT / name / "libapp.so"
        self.host = native_host()
        self.window = None
        self.native_stats = (C.c_uint64 * 4)()
        self._reply = _Reply()
        self._point = (I * 4)()
        self._settings_network = None
        self._hardware = False
        if self.host and hasattr(self.host, "ph_load"):
            # One Rust owner pins the ABI, app and font callbacks until ph_close.
            # ctypes borrows the module for settings and Agent extensions only.
            handles = (P * 2)()
            self.window = self.host.ph_load(
                str(ROOT).encode(), name.encode("ascii"), len(name), handles
            )
            if not self.window:
                raise RuntimeError("Cannot load ABI 16 application")
            self.handle = handles[0]
            try:
                self.lib = C.CDLL(str(path), handle=handles[1])
            except BaseException:
                self._dispose()
                raise
        else:
            self.lib = _lib(path)
            if self.host and isinstance(self.lib, C.CDLL):
                raw = P()
                self.window = self.host.ph_open(
                    _methods(self.lib), name.encode("ascii"), len(name), C.byref(raw)
                )
                self.handle = raw.value
            else:
                self.handle = self.lib.pd_start(name.encode("ascii"), len(name))
        if not self.handle:
            raise RuntimeError("Wrong application library")
        self._settings_idle = None
        stamp = _stamp
        try:
            if name == "settings":
                # The grid, Display and Bluetooth need no Python device adapter.
                # Keep older ABI 16 settings libraries usable without extensions.
                self.adapter = adapter
                network = getattr(self.lib, "pd_settings_network", None)
                if network is not None and adapter is None:
                    network.argtypes, network.restype = [P, Z], Z
                    self._settings_network = network
                lookup = getattr(self.lib, "pd_settings_label", None)
                if lookup is not None:
                    lookup.argtypes, lookup.restype = [P, Z, I, I, C.POINTER(Bitmap), P, Z], I
                    stamp = functools.partial(_settings_stamp, lookup)
                idle = getattr(self.lib, "pd_settings_idle", None)
                if idle is not None:
                    idle.argtypes, idle.restype = [P], C.c_uint32
                    self._settings_idle = idle
            else:
                self.adapter = _driver(name, screen) if adapter is None else adapter
        except BaseException:
            self._dispose()
            raise
        self.mask = functools.lru_cache(96)(stamp)
        self.private_text = name in ("ocr", "scan_qrcode")
        self.raster = Raster(self._paint)
        self.started = time.monotonic()
        self.dirty, self.result, self.press = True, None, None
        self._display_level = None
        self.media_count = self.labels = self.errors = self.frames = 0
        self.hold = None

    def _paint(self, kind, ptr, n, width, height, dest):
        try:
            key = C.string_at(ptr, n)
            if kind == 0:
                # Only cache persistent chrome on text-recognition pages.
                label = _stamp if self.private_text and key not in _CHROME else self.mask
                self.hold, dest[0] = label(key, width, height)
                if self.name == "benchmark" and hasattr(self, "_benchmark_labels"):
                    self._benchmark_labels.add(key)
                self.labels += 1
            else:
                pic = self.adapter.media(key.decode(), width, height, kind == 2)
                if pic is None:
                    return 0
                w, h, raw = pic if isinstance(pic, tuple) else (*pic.size, pic.tobytes())
                self.hold = raw
                dest[0] = Bitmap(C.cast(raw, P), len(raw), w, h)
                self.media_count += 1
            return 1
        except Exception:
            self.errors += 1
            return 0

    def frame(self, borrowed=False):
        if hasattr(self, "_benchmark_labels"):
            self._benchmark_labels.clear()
        try:
            if self.window:
                # A traced benchmark requires the exact label list. Keep that
                # path on the observable callback but never re-run a frame.
                prior = sum(self.native_stats[:3])
                p = self.host.ph_frame(
                    self.window,
                    self.raster,
                    int(hasattr(self, "_benchmark_labels")),
                    self.native_stats,
                )
                self.labels += sum(self.native_stats[:3]) - prior
            else:
                p = self.lib.pd_frame(self.handle, self.raster)
        finally:
            self.hold = None
        if not p:
            raise RuntimeError("Application draw failed")
        self.dirty = False
        # Host copies synchronously into shared memory before the next render.
        # Keep the Rust session alive until the copy finishes.
        if borrowed:
            return memoryview((C.c_ubyte * (640 * 480 * 3)).from_address(p)).cast("B")
        return C.string_at(p, 640 * 480 * 3)

    def _request(self, key, value):
        if self.name == "settings":
            if key == "shade":
                self.result = "settings"
                return
            if key == "brightness":
                try:
                    if value != "read":
                        self.screen.set_backlight(float(max(10, min(100, int(value)))))
                    self._display_level = str(round(self.screen.get_backlight()))
                except Exception:
                    self._display_level = "error"
                return "brightness", self._display_level
            self._display_level = None
            if (
                self._hardware
                and self._settings_network is not None
                and key == "settings"
                and value == "network"
            ):
                buf = C.create_string_buffer(256)
                n = self._settings_network(buf, len(buf))
                if 0 < n <= len(buf):
                    if self.adapter is not None:
                        # A successful native page transition also invalidates
                        # prior configuration and power confirmation tokens.
                        self.adapter._power_armed = False
                        self.adapter._seen.clear()
                    return "network", buf.raw[:n].decode("utf8")
            if self.adapter is None:
                self.adapter = _driver(self.name, self.screen)
        return self.adapter.request(key, value)

    def _resume_display(self):
        # Only Settings::Display requests brightness. Sending its data event
        # on another page would also clear that page's confirmation message.
        previous = self._display_level
        if previous is not None:
            _, level = self._request("brightness", "read")
            if level != previous:
                self.event(5, data=b"brightness\n" + level.encode())

    def event(self, op=0, x=0, y=0, dx=0, dy=0, data=b""):
        now = int((time.monotonic() - self.started) * 1000)
        if self.window:
            for _ in range(8):
                flags = self.host.ph_event(
                    self.window, op, x, y, dx, dy, now, data, len(data), C.byref(self._reply)
                )
                if flags < 0:
                    raise RuntimeError("Native page rejected an event")
                if flags & 1:
                    self.dirty = True
                if flags & 2:
                    self.result = "home"
                if flags & 4:
                    self.result = "open:photos"
                if flags & 16:
                    self._display_level = None
                if not flags & 8:
                    return
                rest = C.string_at(self._reply.data, self._reply.size).decode()
                answer = self._request(*rest.split("\n", 1))
                if not answer:
                    return
                op, data = 5, "\n".join(answer).encode()
            raise RuntimeError("Application request loop")
        for _ in range(8):
            p = P()
            size = self.lib.pd_event(
                self.handle, op, x, y, dx, dy, now, data, len(data), C.byref(p)
            )
            if size < 0 or size > 262144:
                raise RuntimeError("Application event failed")
            if not size:
                return
            verb, _, rest = C.string_at(p, size).decode().partition("\n")
            # Periodic settings reads return synchronously. The Rust page
            # decides whether a changed value needs a new frame. Never clear
            # a dirty flag left by input or by another event in this cycle.
            if not (
                op == 0
                and self.name == "settings"
                and verb == "request"
                and rest.startswith("settings\n")
            ):
                self.dirty = True
            if verb == "request":
                answer = self._request(*rest.split("\n", 1))
                if answer:
                    op, data = 5, "\n".join(answer).encode()
                    continue
            elif verb == "home":
                self.result = verb
            elif verb == "open" and self.name == "camera" and rest == "photos":
                self.result = "open:photos"
            elif verb == "redraw":
                # On Display, a direct Tap/Back redraw means enter(Main).
                # A slider update instead redraws in response to Data (op 5).
                if op in (1, 4) and self.name == "settings":
                    self._display_level = None
            else:
                raise RuntimeError("Unknown application action")
            return
        raise RuntimeError("Application request loop")

    def poll(self):
        self.event()
        if self.result:
            return
        item = self.adapter.read() if hasattr(self.adapter, "read") else None
        if item is not None:
            if isinstance(item, str):
                item = ("sample", item)
            if item[0] in ("frame", "sample") and item[1] != "unavailable":
                self.frames += 1
            if item[0] == "media_ready":
                self.dirty = True
            self.event(5, data="\n".join(item).encode())
        return item

    def back(self):
        # A compositor back packet replaces the entire touch, including the
        # release. A partial contact must not commit a selection or a click.
        if self.window:
            return self._contact(0, 0, -1, 0)
        dragging = self.press is not None and self.name in _DRAG
        self.press = self.end = None
        self.travel = 0
        if dragging:
            self.event(5, data=b"drag\n")
        self.event(4)

    def _contact(self, x, y, down, edges):
        now = time.monotonic()
        action = self.host.ph_contact(
            self.window, x, y, down, edges, int(now * 1000000), self._point
        )
        if action < 0:
            raise RuntimeError("Invalid contact")
        if down == 1:
            if self.press is None:
                self.press = (x, y, now)
        else:
            self.press = None
        if not action:
            return
        if action & 16:
            self.event(5, data=b"drag\n")
        op = action & 15
        if op == 5:
            self.result = "home"
        elif op == 6:
            self.result = "settings"
        elif op == 8:
            self.event(5, data=("drag\n%d %d %d %d" % tuple(self._point)).encode())
        elif op in (1, 2, 3):
            self.event(op, *self._point)
        elif op == 4:
            self.event(4)

    def touch(self, x, y, down, edge=None):
        if self.window:
            if not down and self.press is None:
                return
            edges = 0 if edge is None else 1 if edge is _standalone_edge else 2
            return self._contact(x, y, int(bool(down)), edges)
        if down:
            if self.press is None:
                self.press = x, y, time.monotonic()
                self.travel = 0
            a, b, _ = self.press
            if self.name in _DRAG and not (edge and _rim(a, b)):
                self.event(5, data=f"drag\n{a} {b} {x - a} {y - b}".encode())
            self.end = x, y
            self.travel = max(self.travel, abs(x - a) + abs(y - b))
        elif self.press:
            a, b, start = self.press
            self.press = None
            dx, dy = self.end[0] - a, self.end[1] - b
            rim = edge and _rim(a, b)
            if self.name in _DRAG and not rim:
                self.event(5, data=b"drag\n")
            act = edge(a, b, dx, dy) if edge else None
            if act == "back":
                self.back()
            elif act:
                self.result = act
            elif rim and self.travel >= 16:
                # A cancelled or diagonal edge pull is neither a page swipe
                # nor a tap on a control near the bezel.
                return
            elif self.travel > 32:
                self.event(3, a, b, dx, dy)
            else:
                self.event(2 if time.monotonic() - start > 0.65 else 1, a, b)

    def _dispose(self):
        if self.window:
            self.host.ph_close(self.window)
            self.window = None
        else:
            self.lib.pd_close(self.handle)
        self.handle = None

    def close(self):
        if self.handle:
            try:
                if hasattr(self.adapter, "close"):
                    self.adapter.close()
            finally:
                self._dispose()
                self.handle = self.hold = self.raster = None
                self.mask.cache_clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def run_direct(name):
    from maix import app, display, touchscreen, image

    if name not in CLIENTS and name not in ("settings", "photos"):
        raise ValueError("Not a standalone application")
    screen, touch = display.Display(), touchscreen.TouchScreen()
    direct = getattr(screen, "pinea_rgb", False)

    def show(raw):
        if direct:
            screen.show_rgb(raw)
        else:
            screen.show(image.from_bytes(640, 480, image.Format.FMT_RGB888, raw, copy=True))

    # Direct RGB means the host owns gesture recognition. Independent script
    # entry points use local geometry and do not depend on the desktop's path.
    edge = None if direct else _standalone_edge
    pop_back = getattr(touch, "pop_back", None) if direct else None
    with Application(name, screen) as page:
        page._hardware = True
        ticket = touch.agent_ticket() if direct and hasattr(type(touch), "agent_ticket") else None
        operator = None
        if ticket:
            from operator51 import Live

            operator = Live.join(name, ticket)
            operator.attach(page)
        show(page.frame(borrowed=direct))
        if operator:
            operator.shown(name)
        command = (
            touch.camera_action()
            if not ticket and direct and name == "camera" and hasattr(type(touch), "camera_action")
            else None
        )
        if command in (b'S', b'P'):
            import sdk_sequence

            settle = time.monotonic() + 0.68
        else:
            command = None
        quiet_read = (
            getattr(touch, "read_quiet", None)
            if direct and name not in CAMERAS and name != "imu_ahrs"
            else None
        )
        unchanged = 0
        while not app.need_exit() and not page.result:
            quiet = quiet_read is not None and unchanged >= 16 and page.press is None
            sample = quiet_read() if quiet else touch.read()
            if operator:
                operator.tick(page, sample[2] or getattr(touch, "agent_revoked", False))
                if not operator.active:
                    operator = None
                if page.result:
                    break
            if sample[2]:
                command = None
            if pop_back and pop_back():
                command = None
                page.back()
                unchanged = 0
            else:
                page.touch(*sample, edge=edge)
            if page.result:
                break
            page.poll()
            rendered = page.dirty
            if rendered:
                unchanged = 0
                show(page.frame(borrowed=direct))
                if operator:
                    operator.rendered()
                if hasattr(page.adapter, "presented"):
                    page.adapter.presented()
            elif name != "imu_ahrs":
                unchanged = 0 if sample[2] else min(16, unchanged + 1)
                # Real idle clients return as soon as touch is readable.
                # A short guard keeps an intercepted edge or a test input from
                # turning into an unbounded poll loop.
                if not page.window:
                    time.sleep(0.006 if quiet or sample[2] else 0.015)
            if page.window:
                delay = page.host.ph_wait(
                    page.window,
                    2 | int(bool(sample[2])) | (4 if rendered else 0) | (8 if quiet else 0),
                )
                if delay:
                    time.sleep(delay * 0.001)
            elif name == "imu_ahrs":
                time.sleep(0.005)
            if command and time.monotonic() >= settle:
                if time.monotonic() - settle > 7:
                    page.result = "home"
                elif sdk_sequence.ready(page):
                    # Consume before firing. Never retry a shutter on a slow
                    # write, lost ACK, user contact or teardown failure.
                    action, command = command, None
                    if not app.need_exit() and touch.camera_action() == action:
                        receipt = sdk_sequence.capture_once(page) if action == b'S' else None
                        if touch.camera_ack(receipt):
                            page.result = "home"
        result = page.result
    if not direct and result == "open:photos":
        app.switch_app("photos")
    return result


def visit(host, update, item):
    from native_return import NEXT
    from navigation import edge
    from PIL import Image

    name = item["id"]
    flow = getattr(host, "flow", None)
    selector = name == "benchmark" and flow and flow.alive() and flow.current() == "benchmark"
    if name not in ("settings", "photos") and not selector:
        raise ValueError("Not a system page")
    update("system " + name)
    host.confirm = host.switch_card = None
    blocked = True
    panel = getattr(host, "controls", None)
    covered = False
    try:
        private = (
            object()
            if selector or (flow and name == "photos" and not getattr(flow, "interactive51", False))
            else None
        )
        with Application(name, host.screen, adapter=private) as page:
            page._hardware = private is None
            first = flow.enter(page) if flow else page.frame()
            host.reveal_page(Image.frombytes("RGB", (640, 480), first), host.tile_center(name))
            del first
            # A reveal may have presented an animation buffer. Reuse only an
            # exact, immutable RGB frame this page has submitted to the host.
            clean = None
            if flow:
                flow.shown(name)
            while not host.ending and not page.result:
                if host.app.need_exit():
                    if flow:
                        flow.cancel("back")
                    host.app.set_exit_flag(False)
                    if panel and not NEXT.exists() and panel.back():
                        continue
                    break
                moving = page.press or (panel and panel.moving)
                x, y, down = (
                    host.touch.read0()
                    if moving and hasattr(host.touch, "read0")
                    else host.touch.read()
                )
                if flow and flow.alive():
                    flow.tick(page, down)
                    if page.result:
                        break
                if selector:
                    # No real input may reach this temporary, adapter-free page.
                    # Cancel on touch or timeout, and always leave on completion.
                    if not flow.alive():
                        page.result = "home"
                        break
                elif blocked:
                    blocked = bool(down)
                elif not panel or not panel.input(x, y, down):
                    page.touch(x, y, down, edge)
                if panel and page.result == "settings":
                    page.result = None
                    panel.open()
                if page.result:
                    break
                if panel and name == "settings":
                    # Includes the in-page button, top-edge gesture and Back.
                    # A cancelled pull was never notified, so skip the read.
                    shown = getattr(panel, "notified", False)
                    if covered != shown and page._settings_network is not None:
                        page.event(5, data=b"focus\n0" if shown else b"focus\n1")
                    if covered and not shown:
                        page._resume_display()
                    covered = shown
                page.poll()
                host.activity_tick()
                if (host.bar and host.bar.poll()) or page.dirty:
                    if page.dirty or flow or clean is None or host.buffer is not clean:
                        clean = page.frame()
                    host.output(b'R', clean)
                    # Never keep a native borrowed view, a replaced buffer or
                    # an extra copy of a user frame. Media stays page-local.
                    if (
                        flow
                        or type(clean) is not bytes
                        or len(clean) != 640 * 480 * 3
                        or host.buffer is not clean
                    ):
                        clean = None
                    if flow and getattr(flow, "interactive51", False):
                        flow.rendered()
                if not down:
                    host.standby.maintain(False)
                    if panel and not panel.busy:
                        panel.prime()
                wait = 14 if down or name == "photos" else 70
                # 90 permits VO idle waits without the desktop's special 85 ms
                # deep-idle policy. Touch input wakes the fd immediately.
                quiet = (
                    name == "settings"
                    and not down
                    and not page.press
                    and not (panel and panel.busy)
                    and not (flow and flow.alive())
                    and getattr(host, "touch_wait_fd", None) is not None
                )
                if page.window:
                    wait = page.host.ph_wait(page.window, int(bool(down)) | (16 if quiet else 0))
                elif quiet and page._settings_idle and page._settings_idle(page.handle):
                    wait = 90
                host.wait_desktop(wait)
            clean = None
            result = page.result
    finally:
        host.wait_lift = True
        if panel:
            panel.bind()
            host.panel_frame = None
    if NEXT.exists():
        host.ending = True
        return
    host.ui.settings = result == "settings"
    if not host.ending:
        host.return_page(host.buffer, host.tile_center(name), shade=host.ui.settings)
