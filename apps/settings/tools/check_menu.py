"""Read-only ARM64 SDK test. No network, camera, real user input or writes."""

import ctypes as C
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(root / "sdk"))
import pinea_runtime as rt

assert __debug__ and root == rt.ROOT


class Display:
    def get_backlight(self):
        return 61


class Fixture:
    def __init__(self):
        self.reads = 0
        self.signal = -60

    def request(self, key, value):
        assert key == "settings" and value in (
            "network",
            "clock",
            "info",
            "boot",
            "power",
            "about",
            "maixpy",
            "runtime",
            "sound",
            "usb",
            "locale",
            "comm",
            "camera",
        )
        self.reads += 1
        if value == "network":
            return key, f"wlan0=192.0.2.8|signal={self.signal} dBm"
        return key, "guard=busy"


def draw(p):
    assert len(p.frame()) == 640 * 480 * 3 and p.errors == 0


def suite():
    for i in range(16):
        with rt.Application("settings", Display(), Fixture()) as p:
            draw(p)
            assert p._settings_idle(p.handle)
            if i >= 8:
                p.event(3, 440, 200, -120, 0)
                p.poll()
                draw(p)
            p.event(1, 166 + 308 * (i % 2), 122 + 85 * ((i % 8) // 2))
            if i == 6:
                assert p.result == "settings"
                continue
            if i == 2:
                assert not p._settings_idle(p.handle)
                # Do not poll a Bluetooth session or issue any device commands.
            else:
                p.poll()
            draw(p)
            if i in (0, 4, 8):
                assert p.adapter.reads == 1
            if i == 0:
                p.started -= 6
                p.poll()
                assert p.adapter.reads == 2 and not p.dirty
                p.adapter.signal = -55
                p.started -= 6
                p.poll()
                assert p.adapter.reads == 3 and p.dirty
                draw(p)
                p.event(1, 320, 400)
                assert not p._settings_idle(p.handle)
                draw(p)
                continue
            p.event(4)
            assert not p.result
            p.event(4)
            assert p.result == "home"
    # Validate dynamic numeric bitmaps byte-for-byte, including uncommon values.
    styles = [
        (184, 16, [f"{n} MiB 可用" for n in (1, 10, 221, 309, 587, 1024)]),
        (136, 26, [f"{n}%" for n in range(10, 101)]),
        (117, 22, [f"{n}%" for n in range(101)]),
        (
            256,
            19,
            [f"-{n} dBm" for n in range(1, 128)]
            + ["192.0.2.1", "203.0.113.222", "0.0.0.0", "255.255.255.255", "未连接", "—"],
        ),
    ]
    checks = 0
    with rt.Application("settings", Display()) as p:
        draw(p)
        p.poll()
        assert p.adapter is None
        for width, size, values in styles:
            for s in values:
                hold, bitmap = p.mask(s.encode(), width, size)
                expected = rt._label(s, width, size)
                assert (
                    bitmap.width,
                    bitmap.height,
                    C.string_at(bitmap.data, bitmap.size),
                ) == expected, (s, size)
                checks += 1
        p.event(1, 474, 122)
        draw(p)
        assert p.adapter is None
    a = rt._driver("settings", None)
    b = rt._driver("settings", None)
    assert type(a) is type(b) and a is not b and a._seen is not b._seen
    a.close()
    b.close()
    print(
        "16 tiles passed; matched numeric/status masks:",
        checks,
        "; refresh, idle, adapter lifetime passed",
    )


suite()
