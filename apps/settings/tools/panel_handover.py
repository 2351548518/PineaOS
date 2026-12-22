"""Exercise the ARM64 Wi-Fi editor and its Back paths off-screen with synthetic data."""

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
folder = BASE / "new" if sys.argv[1] == "--staged" else LIVE / "settings"
pins = json.loads((BASE / "pins41.json").read_bytes())["new"]
assert set(pins) == {"libapp.so", "settings_adapter.py", "settings_wireless.py"}
for name, digest in pins.items():
    assert sha256((folder / name).read_bytes()).hexdigest() == digest, name
sys.path[:0] = [str(folder), str(LIVE / "sdk")]
import settings_adapter
import settings_wireless as wifi
import pinea_runtime as sdk

ROWS = ("wifi", "list reconnect\n0 psk -40 PineaLab 电脑热点\n1 open -60 Guest")


class Device(settings_adapter.SettingsAdapter):
    """Supply only the two unavailable inputs: network metadata and a scan batch."""

    def __init__(self):
        super().__init__()
        self._wifi = wifi.Wireless()
        self.scans = self.network_reads = 0
        self.last = None

    def request(self, key, value):
        if (key, value) == ("settings", "network"):
            self.network_reads += 1
            return "settings", "wlan0=未连接"
        assert key == "wifi"
        w = self._wifi
        if value == "scan":
            self.scans += 1
            assert self.scans == 1 and not w.stage
            w.items = [("PineaLab 电脑热点", "psk", -40), ("Guest", "open", -60)]
            w.stage = "list"
            w.expiry = time.monotonic() + 120
            response = w._rows()
            assert response == ROWS
            return response
        # Never dispatch connect, save, QR, or any system operation.
        assert value in (
            "select 0",
            "select 1",
            "delete",
            "continue",
            "back",
            "exit",
        ) or value.startswith("key ")
        self.last = super().request(key, value)
        return self.last


def verify(app, adapter):
    w = adapter._wifi
    labels = []
    mask = app.mask

    def label(key, width, height):
        assert b"PineaCam" not in key and b"@wifi-edit" not in key
        labels.append(key.decode())
        return mask(key, width, height)

    def paint(*expected):
        labels.clear()
        raw = app.frame()
        assert len(raw) == 640 * 480 * 3 and not app.errors and not app.result
        for text in expected:
            assert any(text in s for s in labels), text
        return Image.frombytes("RGB", (640, 480), raw)

    def tap(x, y):
        app.touch(x, y, True)
        app.touch(x, y, False)

    def key(char):
        for r, keys in enumerate(("1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm_.")):
            if char in keys:
                tap(45 + 61 * keys.index(char), 176 + 60 * r)
                return
        raise ValueError("Unexpected test character")

    def visible(expected):
        assert w.stage == "edit" and w.secret == expected
        pic = paint("隐藏", "返回列表")
        width = 16 * len(expected)
        strip = adapter.media("@wifi-edit/0", width, 32)
        assert strip and pic.crop((53, 97, 53 + width, 129)).tobytes() == strip[2]
        return pic

    def listed():
        assert w.stage == "list" and not w.secret and w.choice is None
        assert adapter.media("@wifi-edit/0", 16, 32) is None
        return paint("原热点已断开", "PineaLab 电脑热点", "Guest", "返回网络")

    with patch.object(app, "mask", label):
        tap(320, 120)
        network = paint("未连接", "当前未连接", "选择 Wi-Fi")
        network.save(BASE / "network.png")
        tap(103, 402)
        listing = listed()
        listing.save(BASE / "list.png")
        tap(132, 151)
        assert adapter.last == ("wifi", "edit") and not w.secret
        empty = paint("返回列表", "输入 8")
        print("PASS disconnected network hint, reconnect list and selection")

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
        for ch in "2026":
            key(ch)
        original = b"PineaCam#2026"
        pic = visible(original)
        pic.save(BASE / "input.png")
        tap(560, 113)
        count = app.media_count
        hidden = paint("显示")
        box = (53, 97, 469, 129)
        assert hidden.crop(box).tobytes() != pic.crop(box).tobytes()
        assert app.media_count == count

        # Confirm while masked. Going back must not reveal or lose the key.
        tap(546, 420)
        assert w.stage == "confirm" and adapter.media("@wifi-edit/0", 16, 32) is None
        paint("修改密码", "无需先打开原热点")
        tap(110, 405)
        assert adapter.last == ("wifi", f"resume {len(original)}")
        assert w.stage == "edit" and w.secret == original
        assert paint("显示").crop(box).tobytes() == hidden.crop(box).tobytes()
        assert app.media_count == count
        tap(560, 113)
        visible(original)
        tap(401, 420)
        key("7")
        corrected = b"PineaCam#2027"
        visible(corrected)
        tap(546, 420)
        assert w.stage == "confirm"
        app.back()
        visible(corrected)
        print("PASS visible, masked, modify button, correction and system back")

        tap(120, 48)
        assert adapter.last == ROWS and listed().tobytes() == listing.tobytes()
        tap(132, 151)
        assert w.stage == "edit" and not w.secret and paint().tobytes() == empty.tobytes()
        key("a")
        visible(b"a")
        app.back()
        assert adapter.last == ROWS
        listed()
        tap(132, 218)
        assert w.stage == "confirm" and w.choice == 1
        paint("开放网络", "返回列表")
        app.back()
        assert adapter.last == ROWS
        listed()
        app.back()
        assert adapter.last == ("wifi", "exit") and not w.stage and not w.secret
        assert adapter.network_reads == 2 and adapter.scans == 1
        assert paint("当前未连接").tobytes() == network.tobytes()
        print("PASS clear on editor exit, open network back, list to network without rescanning")


def main():
    device = Device()
    lib = sdk._lib

    def resolve(path):
        assert path == LIVE / "settings" / "libapp.so"
        return lib(folder / "libapp.so")

    with (
        patch.object(sdk, "_lib", resolve),
        patch.dict(sys.modules, {"maix": None}),
        patch.object(wifi, "_context", return_value=("reconnect", (b"5", b"old"))),
        patch.object(
            wifi, "_send", side_effect=AssertionError("No supplicant commands")
        ) as commands,
        patch.object(
            wifi.socket, "socket", side_effect=AssertionError("No live sockets")
        ) as sockets,
    ):
        with sdk.Application("settings", adapter=device) as app:
            verify(app, device)
        commands.assert_not_called()
        sockets.assert_not_called()


if __name__ == "__main__":
    print(sys.argv[1], "640x480, simulated wireless environment")
    main()
