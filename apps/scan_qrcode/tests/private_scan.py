"""Private ARM64 acceptance for scan_qrcode. Run only under maintenance.

Real camera buffers are immediately discarded. Only generated symbols reach
detectors and the off-screen Rust renderer. The Maix package initializer is
never run; a local in-memory UART is the sole communication implementation.
"""

import argparse
import importlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import sys
import time
from types import ModuleType, SimpleNamespace


# Standalone copies of the test symbols in native_symbols.py. The device
# needs this script and an installed PineaSDK tree, no fixture directory.
QR = (
    "0000000000000000000000000",
    "0000000000000000000000000",
    "0011111110100010111111100",
    "0010000010110100100000100",
    "0010111010111110101110100",
    "0010111010101010101110100",
    "0010111010011110101110100",
    "0010000010101010100000100",
    "0011111110101010111111100",
    "0000000000000000000000000",
    "0011001110000010010111100",
    "0011101000000011110000000",
    "0010011010110010101101000",
    "0000111000101111010101100",
    "0000011111101101100100100",
    "0000000000100110010011100",
    "0011111110011100101111100",
    "0010000010101000100000100",
    "0010111010110011111100100",
    "0010111010011011101001100",
    "0010111010011010001110000",
    "0010000010110110001010100",
    "0011111110101101110001100",
    "0000000000000000000000000",
    "0000000000000000000000000",
)
TAG = (
    "11111111",
    "11101011",
    "10001111",
    "11000101",
    "11101011",
    "11001111",
    "11101111",
    "11111111",
)
BAR = "101" + "".join("0001101" if c == "L" else "0100111" for c in "LLGGLG")
BAR += "01010" + "1110010" * 5 + "1001000" + "101"
SYMBOLS = {"qr": (QR, 12), "tag": (TAG, 32), "bar": ((BAR,) * 40, 3)}


def _symbol(image, mode):
    rows, scale = SYMBOLS[mode]
    x = (640 - len(rows[0]) * scale) // 2
    y = (480 - len(rows) * scale) // 2
    raw = bytearray(b"\xff" * (640 * 480 * 3))
    for n, bits in enumerate(rows):
        strip = b"".join((b"\0" if bit == "1" else b"\xff") * (3 * scale) for bit in bits)
        for k in range(scale):
            off = ((y + n * scale + k) * 640 + x) * 3
            raw[off : off + len(strip)] = strip
    return image.from_bytes(640, 480, image.Format.FMT_RGB888, bytes(raw), copy=True)


def _require(ok):
    if not ok:
        raise RuntimeError()


def _native_only():
    # Importing 'maix' normally starts the default communication listener.
    # Build an empty package with its search path. Do not execute __init__.py.
    _require(not any(k == "maix" or k.startswith("maix.") for k in sys.modules))
    spec = importlib.util.find_spec("maix")
    _require(spec is not None and spec.submodule_search_locations)
    package = ModuleType("maix")
    package.__path__ = list(spec.submodule_search_locations)
    package.__package__ = "maix"
    sys.modules["maix"] = package
    ext_spec = importlib.util.find_spec("maix._maix")
    _require(ext_spec and isinstance(ext_spec.loader, importlib.machinery.ExtensionFileLoader))
    native = importlib.import_module("maix._maix")
    return native.camera.Camera, native.image


class FixtureBridge:
    def __init__(self, camera, image):
        self.camera, self.image = camera, image
        self.opens = self.closed = self.buffers = 0
        self.ports = self.sent = self.port_closes = 0
        self.mode = "qr"

    def install(self):
        # Expose no real app, serial, peripheral or comm objects to QrAdapter.
        fake = ModuleType("maix")
        fake.app = SimpleNamespace(
            get_sys_config_kv=lambda k, v: "uart" if (k, v) == ("comm", "method") else ""
        )
        fake.comm = SimpleNamespace(CommProtocol=self.port)
        fake.camera = SimpleNamespace(Camera=self.open)
        fake.image = self.image
        sys.modules["maix"] = fake
        for name in ("camera", "image", "comm", "app"):
            sys.modules["maix." + name] = getattr(fake, name)

    def open(self, *args):
        _require(self.opens == self.closed and self.opens < 3)
        _require(args == (640, 480, self.image.Format.FMT_RGB888))
        camera = self.camera(*args)
        self.opens += 1

        def read():
            # Never call resize, to_bytes, detection or any other method on
            # the sensor frame. Never even pass it to adapter.read().
            if camera.read() is None:
                return None
            self.buffers += 1
            return _symbol(self.image, self.mode)

        def close():
            camera.close()
            self.closed += 1

        return SimpleNamespace(read=read, close=close)

    def port(self):
        self.ports += 1

        def report(op, data):
            _require(op == 0x06 and data == b"PINEA-QR-TEST")
            self.sent += 1
            return 0

        def close():
            self.port_closes += 1

        return SimpleNamespace(report=report, close=close)


def _exercise(application, bridge, check_stream=False):
    with application("scan_qrcode") as page:
        driver = page.adapter

        def draw():
            _require(len(page.frame()) == 640 * 480 * 3 and not page.errors and page.labels > 0)

        def tap(x, y):
            page.touch(x, y, True)
            page.touch(x, y, False)
            draw()

        def sample(mode, expected_ports=0):
            _require(driver._mode == mode and driver._camera is not None)
            bridge.mode = mode
            before = page.media_count
            deadline = time.monotonic() + 4
            while True:
                event = page.poll()
                if event is not None:
                    break
                _require(time.monotonic() < deadline)
                time.sleep(0.01)
            _require(event[0] == "frame" and len(driver._hits) == 1)
            _require(driver._revealed is None and bridge.ports == expected_ports)
            packet = driver._hits[0][1]
            if mode == "tag":
                _require(len(packet) == 11 and int.from_bytes(packet[1:3], "little") == 7)
            else:
                _require(packet == {"bar": b"2000000000008", "qr": b"PINEA-QR-TEST"}[mode])
            draw()
            _require(page.media_count == before + 1)

        draw()
        _require(page.poll() is None and bridge.opens == 0)
        tap(300, 336)
        sample("qr")
        tap(114, 431)
        sample("bar")
        tap(526, 431)
        sample("tag")
        tap(320, 431)
        sample("qr")
        tap(520, 44)  # release, not just a paused preview
        _require(bridge.opens == bridge.closed == 1 and not driver._hits)
        _require(page.poll() is None and driver._camera is None and driver._frame is None)

        tap(300, 336)
        sample("qr")
        tap(520, 342)  # lock the result, release the camera, hide the content
        _require(bridge.opens == bridge.closed == 2 and driver._locked)
        _require(page.poll() is None and driver._revealed is None and not bridge.ports)
        tap(315, 365)  # reveal
        _require(driver._revealed == 0)
        tap(320, 422)
        tap(420, 361)  # a tap on the hold button must never send
        _require(not bridge.ports)
        page.event(2, 420, 361)
        draw()
        page.event(2, 420, 361)  # no replay
        _require(bridge.ports == bridge.sent == bridge.port_closes == 1)
        page.event(4)  # hide
        _require(driver._revealed is None)
        page.event(4)  # clear
        _require(not driver._hits and driver._frame is None and driver._mode is None)
        if check_stream:
            tap(520, 44)
            tap(420, 360)  # no stream on short tap
            _require(bridge.opens == 2 and bridge.ports == 1 and not driver._until)
            page.event(2, 420, 360)
            draw()
            _require(driver._until > time.monotonic() and bridge.opens == 3)
            sample("qr", 2)
            sample("qr", 2)  # identical synthetic code must not repeat
            _require(bridge.sent == bridge.port_closes == 2)
            tap(520, 44)
            _require(not driver._until and not driver._seen and bridge.closed == 3)
        page.event(4)  # home
        _require(
            page.result == "home" and page.frames == bridge.buffers == (7 if check_stream else 5)
        )
    _require(not page.handle and driver._camera is None and not driver._hits)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-camera", required=True, action="store_true")
    parser.add_argument(
        "--check-stream", action="store_true", help="extra mock UART loop with generated QR only"
    )
    parser.add_argument("--root", type=Path, default=Path("/opt/pineacam/apps16"))
    args = parser.parse_args()
    if sys.platform != "linux" or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Requires the target's isolated python3 -I -B")
    # Suppress native SDK stdout/stderr for the full lifetime of the process,
    # including library finalizers. Emit only fixed counters or line numbers.
    out = os.dup(1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    try:
        import resource
        import signal

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        signal.alarm(24)
        root = args.root.resolve(strict=True)
        sys.path.insert(0, str(root / "sdk"))
        import pinea_runtime as runtime

        _require(runtime.ROOT == root)
        bridge = FixtureBridge(*_native_only())
        bridge.install()
        _exercise(runtime.Application, bridge, args.check_stream)
        os.write(
            out,
            (
                f"PASS scan_qrcode opens={bridge.opens} closes={bridge.closed} "
                f"synthetic_frames={bridge.buffers} modes=3 mock_uart={bridge.sent} home=1\n"
            ).encode("ascii"),
        )
        return 0
    except BaseException as exc:
        tb, lines = exc.__traceback__, []
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                lines.append(str(tb.tb_lineno))
            tb = tb.tb_next
        os.write(out, ("FAIL scan_qrcode steps=" + ",".join(lines) + "\n").encode("ascii"))
        return 1
    finally:
        os.close(out)


if __name__ == "__main__":
    raise SystemExit(main())
