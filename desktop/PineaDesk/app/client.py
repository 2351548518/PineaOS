"""Child-side adapter. Changes apply to this one Python process only."""

import os
import sys
import mmap
import socket
import time
import runpy
import select
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session import (
    WIDTH,
    HEIGHT,
    CAPACITY,
    POS,
    APPS,
    SIZES,
    verified,
    RESOURCE_CLIENTS,
    MAP_ENTRIES,
    MAP_ROOT,
)


class ReturnToDesk(BaseException):
    """Stop without turning an outstanding press into an unintended release."""


def _scanner_uart(comm, exchange, rust_page):
    """Only the dedicated scanner process changes its own Maix binding."""

    def request_port():
        if exchange(b'UART?') != b'K':
            raise ReturnToDesk()

    if not rust_page:
        # Original firmware may use the device directly during startup.
        request_port()
        return
    constructor = getattr(comm, "CommProtocol", None)
    if constructor is None:
        return

    def open_port(*args, **kwargs):
        request_port()
        return constructor(*args, **kwargs)

    comm.CommProtocol = open_port


def _thermal_flip():
    # MaixCAM2 SDK set_hmirror/set_vflip use absolute panel flags. Applying
    # these by reopening the host VO would extinguish the entire desktop.
    from maix import sys as board

    settings = board.device_configs()
    return bool(int(settings.get("disp_mirror") or 0)), bool(int(settings.get("disp_flip") or 0))


def _mirror(raw, channels, horizontal, vertical):
    if not horizontal and not vertical:
        return raw
    from PIL import Image

    pic = Image.frombytes("RGB" if channels == 3 else "RGBA", (WIDTH, HEIGHT), raw)
    if horizontal:
        pic = pic.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if vertical:
        pic = pic.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return pic.tobytes()


def _check_live_ui(name):
    # The vendor's launcher can switch releases on startup. The named
    # original program still controls all its own login, OTA and lifecycle.
    if name in MAP_ENTRIES:
        module = sys.modules.get("device.cam2_app")
        if not getattr(module, "__file__", None):
            raise ReturnToDesk()
        expected = MAP_ROOT / "releases" / "1.1.12" / "apps" / name / "device" / "cam2_app.py"
        if not verified(name) or Path(module.__file__).resolve() != expected:
            raise ReturnToDesk()


def serve(name, link, frame):
    if name == "@idle":
        from pacing import lower_priority, restore_priority

        priority = lower_priority()
    from maix import app, display, touchscreen, image, err, comm, key

    # The host owns the default communications listener.
    comm.rm_default_comm_listener()
    key.rm_default_listener()
    if name == "@idle":
        # Only import general-purpose libraries. No app, workspace or media is
        # touched until a registered app is actually chosen by the user.
        from session import warmable, SDK_ROOT

        link.settimeout(None)
        if not select.select([link], [], [], 0)[0]:
            import http.client, json, datetime, subprocess, sqlite3, tempfile
        # SDK16 preload: none of the landing screens needs OpenCV/NumPy.
        # Individual vision/benchmark operations import them when selected.
        if (SDK_ROOT / "sdk/pinea_runtime.py").is_file() and not select.select([link], [], [], 0)[
            0
        ]:
            # No application, live media or model is touched before selection.
            sys.path.insert(0, str(SDK_ROOT / "sdk"))
            try:
                from pinea_runtime import native_host

                if native_host() is None:
                    from pinea_runtime import _font

                    for n in (15, 16, 18, 26):
                        if select.select([link], [], [], 0)[0]:
                            break
                        _font(n)
            except (ImportError, OSError, ValueError):
                pass
        link.sendall(b'W')
        selection = link.recv(48)
        if not selection:
            return
        restore_priority(priority)
        name = selection.decode("ascii")
        if not warmable(name) or not verified(name):
            raise ValueError("Invalid warm client")
        os.chdir(APPS / name)
        link.settimeout(5)
        app.set_exit_flag(False)
    from session import SDK_ROOT, sdk_ready

    rust_page = sdk_ready(name)
    lock = threading.RLock()
    input_created = False
    last_io = 0.0
    mirror = flip = False

    def exchange(op):
        nonlocal last_io
        with lock:
            link.sendall(op)
            result = link.recv(12)
            if name in RESOURCE_CLIENTS:
                last_io = time.monotonic()
            if not result:
                raise ConnectionError("Display session ended")
            if result == b'X':
                app.set_exit_flag(True)
                raise ReturnToDesk()
            return result

    class Surface:
        pinea_rgb = name == "minicpm_go" or rust_page

        def __init__(self, width=-1, height=-1, format=None, device=None, open=True):
            if not rust_page:
                _check_live_ui(name)
            if width not in (-1, WIDTH) or height not in (-1, HEIGHT) or device:
                raise ValueError("Unsupported surface")
            self.opened = open
            self.count = 0
            self.next = 0
            if name == "thermal160_camera" and not rust_page:
                self.default_mirror, self.default_flip = _thermal_flip()

        def set_hmirror(self, en):
            nonlocal mirror
            if name != "thermal160_camera":
                raise ValueError("This surface has fixed orientation")
            mirror = self.default_mirror != bool(en)
            return err.Err.ERR_NONE

        def set_vflip(self, en):
            nonlocal flip
            if name != "thermal160_camera":
                raise ValueError("This surface has fixed orientation")
            flip = self.default_flip != bool(en)
            return err.Err.ERR_NONE

        def width(self):
            return WIDTH

        def height(self):
            return HEIGHT

        def format(self):
            return image.Format.FMT_RGB888

        def is_opened(self):
            return self.opened

        def is_closed(self):
            return not self.opened

        def open(self, *a, **k):
            self.opened = True
            return err.Err.ERR_NONE

        def close(self):
            self.opened = False
            return err.Err.ERR_NONE

        def show_rgb(self, raw):
            # Pillow already packed this RGB frame. Avoid creating a Maix image
            # only to convert it back to bytes for this same shared buffer.
            if not self.pinea_rgb or not self.opened or not input_created:
                raise RuntimeError("Direct RGB unavailable")
            if not isinstance(raw, (bytes, memoryview)) or len(raw) != SIZES[b'R']:
                raise ValueError("Invalid RGB frame")
            with lock:
                frame[: len(raw)] = raw
                exchange(b'R')
            return err.Err.ERR_NONE

        def show(self, img, fit=None):
            if not self.opened:
                raise RuntimeError("Closed surface")
            self.count += 1
            # In Go 0.4.1 the optional splash is the only pre-touch display.
            # The desktop is already drawing an opening animation.
            if name == "minicpm_go" and not input_created:
                return err.Err.ERR_NONE
            # The known benchmark starts with a solid black "loading..." frame.
            # Keep the fully rendered opening screen until its actual menu arrives.
            if (
                name == "benchmark"
                and not rust_page
                and self.count == 1
                and img.format() == image.Format.FMT_RGB888
            ):
                return err.Err.ERR_NONE
            if img.width() != WIDTH or img.height() != HEIGHT:
                img = img.resize(WIDTH, HEIGHT, image.Fit.FIT_CONTAIN if fit is None else fit)
            if img.format() == image.Format.FMT_RGBA8888:
                op = b'Q'
            else:
                if img.format() != image.Format.FMT_RGB888:
                    img = img.to_format(image.Format.FMT_RGB888)
                op = b'R'
            if name == "benchmark" and not rust_page:
                delay = self.next - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                self.next = time.monotonic() + 1 / 25
            with lock:
                raw = img.to_bytes()
                if len(raw) != SIZES[op]:
                    raise ValueError("Unexpected image bytes")
                if mirror or flip:
                    raw = _mirror(raw, 3 if op == b'R' else 4, mirror, flip)
                frame[: len(raw)] = raw
                exchange(op)
            return err.Err.ERR_NONE

    class Input:
        def __init__(self, *args, **kwargs):
            nonlocal input_created
            input_created = True
            self.opened = True
            self.back = False

        def pop_back(self):
            back, self.back = self.back, False
            return back

        def agent_ticket(self):
            if not rust_page or not self.opened:
                return None
            ticket = exchange(b'Y?')
            return ticket.hex() if len(ticket) == 8 else None

        def decode(self, data):
            if data[:1] == b'~' and rust_page:
                self.agent_revoked = True
                data = data[1:]
            if data == b'<' and rust_page:
                self.back = True
                return [0, 0, 0]
            return list(POS.unpack(data))

        def read(self):
            data = exchange(b'T') if self.opened else None
            if not data:
                return [0, 0, 0]
            x, y, down = self.decode(data)
            if name == "thermal160_camera" and not rust_page:
                # This firmware's thermal page tests its back rectangle even
                # on lift. Never treat an idle sample as a click inside it.
                if not down:
                    return [0, 0, 0]
                if mirror:
                    x = WIDTH - 1 - x
                if flip:
                    y = HEIGHT - 1 - y
            return [x, y, down]

        def read_idle(self):
            if name != "minicpm_go" or not self.opened:
                return self.read()
            # Single bounded wait + read. A stop request still gets an X.
            return list(POS.unpack(exchange(b'J')))

        def read_quiet(self):
            if not rust_page or not self.opened:
                return self.read()
            return self.decode(exchange(b'Z'))

        def navigation(self, x, y, dx, dy):
            from navigation import edge

            action = edge(x, y, dx, dy)
            if name == "minicpm_go":
                if action == "settings":
                    exchange(b'D')
                elif action == "home":
                    exchange(b'H')
            return action

        def activity_page(self):
            if name == "minicpm_go":
                return {b'1': "后台中心", b'2': "屏幕操作"}.get(exchange(b'B'))

        def open_managed(self, app_id):
            if name != "minicpm_go" or not self.opened or not app_id.isascii():
                raise ValueError("应用切换不可用")
            if exchange(b'O' + app_id.encode("ascii")) != b'K':
                raise ValueError("目标应用未通过桌面校验")

        def run_sequence(self, steps, tag):
            if name != "minicpm_go" or not self.opened:
                raise ValueError("不支持连续操作")
            raw = (tag + "|" + ",".join(steps)).encode("ascii")
            if len(raw) > 128 or exchange(b'Q' + raw) != b'K':
                raise ValueError("任务校验失败，请检查应用是否可用")

        def camera_action(self):
            if name == "camera" and self.opened:
                return exchange(b'Q?')

        def camera_ack(self, receipt):
            import json

            if name != "camera" or not self.opened:
                return False
            raw = json.dumps(receipt, separators=(",", ":")).encode("ascii")
            return len(raw) < 480 and exchange(b'F' + raw) == b'K'

        def park(self):
            if name != "minicpm_go" or not self.opened:
                raise ValueError("Cannot park")
            with lock:
                # No frame needs to survive in the shared transport while idle.
                frame[:] = bytes(CAPACITY)
                previous = link.gettimeout()
                try:
                    link.settimeout(None)
                    exchange(b'P')
                except (ConnectionError, OSError):
                    raise ReturnToDesk()
                finally:
                    link.settimeout(previous)

        def available(self, timeout=0):
            end = time.monotonic() + max(0, timeout) / 1000
            while self.opened and not app.need_exit():
                if exchange(b'A') == b'1':
                    return True
                if timeout >= 0 and time.monotonic() >= end:
                    break
                time.sleep(0.012)
            return False

        def open(self):
            self.opened = True
            return err.Err.ERR_NONE

        def close(self):
            self.opened = False
            return err.Err.ERR_NONE

        def is_opened(self):
            return self.opened

    display.Display = Surface
    touchscreen.TouchScreen = Input
    target = APPS / name
    if not verified(name) or Path.cwd() != target:
        raise ValueError("Application changed")
    if not rust_page:
        sys.path.insert(0, str(target))
    sys.argv = [str(target / "main.py")]
    exchange(b'I')
    if name == "scan_qrcode":
        _scanner_uart(comm, exchange, rust_page)

    def entry():
        if rust_page:
            sys.path.insert(0, str(SDK_ROOT / "sdk"))
            import pinea_runtime

            if getattr(pinea_runtime, "BACK_INPUT", 0) == 1:
                if exchange(b'V') != b'K':
                    raise ReturnToDesk()
            outcome = pinea_runtime.run_direct(name)
            if name == "camera" and outcome == "open:photos":
                exchange(b'G')
            return
        from session import SDK_CAMERAS

        if name in SDK_CAMERAS:
            raise ReturnToDesk()
        runpy.run_path(sys.argv[0], run_name="__main__")

    if name not in RESOURCE_CLIENTS:
        entry()
        return
    original_exit = app.need_exit

    def need_exit():
        if original_exit():
            return True
        # Idle error screens (especially HID not configured) can check only
        # app.need_exit(). Never poll the host while a normal frame is flowing.
        if time.monotonic() - last_io > 0.15 and exchange(b'L') == b'Y':
            app.set_exit_flag(True)
            return True
        return False

    app.need_exit = need_exit
    try:
        entry()
    finally:
        app.need_exit = original_exit


def main():
    name = sys.argv[1]
    fd, channel = map(int, sys.argv[2:4])
    os.set_inheritable(channel, False)
    os.set_inheritable(fd, False)
    with (
        socket.socket(fileno=channel) as link,
        mmap.mmap(fd, CAPACITY, access=mmap.ACCESS_WRITE) as buf,
    ):
        os.close(fd)
        link.settimeout(5)
        try:
            serve(name, link, buf)
        except ReturnToDesk:
            pass
        except SystemExit as exc:
            if exc.code not in (0, None):
                raise
        except Exception as exc:
            tb = exc.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            # Return the location and type only. Never send exception text or user data.
            position = Path(tb.tb_frame.f_code.co_filename).name + ":" + str(tb.tb_lineno)
            link.sendall(
                b'!' + (type(exc).__name__ + " " + position).encode("ascii", "replace")[:76]
            )
            raise
        try:
            link.sendall(b'E')
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    main()
