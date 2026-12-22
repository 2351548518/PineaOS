"""On-device smoke test of the Maix image API without opening a camera or peripherals."""

from pathlib import Path
import sys
from types import SimpleNamespace

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(BASE / "app"),
    str(BASE.parents[1] / "frameworks/PineaSDK/app"),
    str(BASE.parent / "sdk"),
    str(BASE.parent / "candidate/sdk"),
]

from color_adapter import ColorAdapter
from maix import image


def check():
    rgb = bytearray(b"\xff" * (320 * 240 * 3))
    for y in range(240):
        if 65 <= y < 175:
            start = (y * 320 + 100) * 3
            rgb[start : start + 120 * 3] = bytes((255, 0, 0)) * 120
    frame = image.from_bytes(320, 240, image.Format.FMT_RGB888, bytes(rgb), copy=True)
    d = ColorAdapter()
    # Set only the in-memory input, bypassing the opening/configuration request.
    d._camera = SimpleNamespace(read=lambda: frame, close=lambda: None)
    d._image = image
    packets = []
    d._port = SimpleNamespace(report=lambda k, b: packets.append((k, len(b))), close=lambda: None)
    try:
        key, raw = d.read()
        assert key == "frame" and raw, ("detector", d.error)
        assert packets == [(8, 16)], packets
        row = list(map(int, raw.splitlines()[0].split()))
        assert len(row) == 7 and abs(row[4] - 160) < 4 and abs(row[5] - 120) < 4
        assert d.media("@camera", 384, 288)[:2] == (384, 288)
        d.request("freeze", "1")
        assert d.read() is None and d._port is None
        changed = d.request("color_set", "1 0 100 25 127 10 127")
        assert changed[0] == "color_preview" and changed[1], ("binary", d.error)
        assert d.media("@camera", 384, 288)[:2] == (384, 288)
        name, raw = d.request("color_pick", "160 120")
        assert name == "color_pixel", "point sampling"
        r, g, b, l, a, v = map(int, raw.split())
        assert r > 220 and g < 20 and b < 20 and 35 < l < 75 and a > 20
        print("PASS find_blobs geometry, binary, frozen sample, RGB preview")
    finally:
        d.close()


if __name__ == "__main__":
    check()
