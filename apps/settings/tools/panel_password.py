"""Off-screen ABI test. All names, input and network metadata are synthetic."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch
from PIL import Image

BASE = Path(__file__).resolve().parent
LIVE = Path("/opt/pineacam/apps16").resolve()
if not __debug__ or sys.argv[1:] not in (["--staged"], ["--installed"]):
    raise SystemExit("Use --staged or --installed")
stage = sys.argv[1] == "--staged"
folder = BASE / "new" if stage else LIVE / "settings"
for n, digest in json.loads((BASE / "pins40.json").read_bytes())["new"].items():
    assert sha256((folder / n).read_bytes()).hexdigest() == digest
sys.path[:0] = [str(folder), str(LIVE / "sdk")]
import settings_adapter
import settings_wireless
import pinea_runtime as sdk


class Device(settings_adapter.SettingsAdapter):
    def request(self, key, value):
        if (key, value) == ("settings", "network"):
            return "settings", "wlan0=192.0.2.5|signal=-42 dBm"
        assert key == "wifi"
        if value == "scan":
            return "wifi", "list online\n0 current-psk -40 PineaLab"
        if value == "select 0":
            self._wifi = settings_wireless.Wireless()
            self._wifi.stage = "edit"
            self._wifi.expiry = time.monotonic() + 120
            return "wifi", "edit"
        assert value in ("continue", "exit", "delete") or value.startswith("key ")
        return super().request(key, value)


def verify():
    adapter = Device()
    lib = sdk._lib

    def resolve(p):
        assert p.name == "libapp.so" and p.parent.name == "settings"
        return lib(folder / p.name if stage else p)

    with patch.object(sdk, "_lib", resolve), sdk.Application("settings", adapter=adapter) as app:

        def tap(x, y):
            app.touch(x, y, True)
            app.touch(x, y, False)

        def drag(dx):
            app.touch(250, 111, True)
            app.touch(250 + dx, 111, True)
            app.touch(250 + dx, 111, False)

        def paint():
            raw = app.frame()
            assert len(raw) == 640 * 480 * 3 and not app.errors and not app.result
            return Image.frombytes("RGB", (640, 480), raw)

        def edit():
            tap(103, 402)
            tap(132, 151)
            assert adapter._wifi.stage == "edit" and not adapter._wifi.secret
            return paint()

        def row(pic):
            return pic.crop((53, 97, 469, 129)).tobytes()

        def check_window(start):
            pic = paint()
            n = min(26, len(w.secret))
            expected = adapter.media(f"@wifi-edit/{start}", 16 * n, 32)
            assert pic.crop((53, 97, 53 + 16 * n, 129)).tobytes() == expected[2]
            return pic

        mask = app.mask

        def labels(key, width, height):
            assert b"PineaCam" not in key and b"@wifi-edit" not in key
            return mask(key, width, height)

        app.mask = labels
        try:
            tap(320, 120)
            empty = edit()
            w = adapter._wifi

            # Type with the actual key locations, including case, symbols and a correction.
            def key(char):
                for r, keys in enumerate(("1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm_.")):
                    if char in keys:
                        tap(45 + 61 * keys.index(char), 176 + 60 * r)
                        return
                raise ValueError("Unexpected synthetic test key")

            tap(55, 422)
            key("p")
            tap(55, 422)
            for ch in "inea":
                key(ch)
            tap(55, 422)
            key("c")
            tap(55, 422)
            for ch in "am":
                key(ch)
            tap(173, 421)
            tap(167, 172)
            tap(173, 421)
            for ch in "2027":
                key(ch)
            tap(402, 421)
            key("6")
            assert w.secret == b"PineaCam#2026"
            visible = check_window(0)
            visible.save(BASE / "input.png")
            assert row(visible) != row(empty)
            app.started -= 90
            app.poll()
            assert row(visible) == row(paint())
            before = app.media_count
            tap(560, 113)
            masked = paint()
            assert app.media_count == before and row(masked) != row(visible)
            tap(285, 421)
            assert w.secret[-1] == 32
            paint()
            assert app.media_count == before
            tap(596, 113)
            check_window(0)
            tap(402, 425)
            assert row(visible) == row(paint())
            print(
                "PASS default visible, after 90s tick, mixed case, symbols, space, delete, hide and show"
            )
            for ch in "abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmn":
                key(ch)
            assert len(w.secret) == 63
            key("e")
            assert len(w.secret) == 63
            tail = check_window(37)
            tail.save(BASE / "long.png")
            drag(102)
            check_window(13)
            tap(34, 111)
            check_window(0)
            drag(-112)
            check_window(24)
            tap(486, 111)
            check_window(37)
            tap(34, 111)
            tap(401, 421)
            check_window(36)
            assert len(w.secret) == 62
            print("PASS length limit, swipe, both arrows and following edits")
            before = app.media_count
            tap(546, 420)
            assert w.stage == "confirm" and adapter.media("@wifi-edit/0", 16, 32) is None
            paint()
            assert app.media_count == before
            app.back()
            paint()
            assert not w.secret and not w.stage
            assert row(edit()) == row(empty)
            key("a")
            w = adapter._wifi
            check_window(0)
            w.expiry = 0
            assert app.poll() == ("wifi", "result expired")
            paint()
            assert not w.secret and not app.errors
            print("PASS confirm, back, clean re-entry and expiration. No radio operations.")
        finally:
            app.mask = mask


if __name__ == "__main__":
    print(sys.argv[1], "RGB 640x480, test data only")
    verify()
