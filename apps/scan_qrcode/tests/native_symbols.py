"""Optional MaixPy smoke test using generated symbols only.

No camera, display, UART, network, files or logs of decoded content. Run on
the target with python3 -B tests/native_symbols.py to exercise its SDK.
"""

from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from qr_adapter import QrAdapter

# Black modules generated with OpenCV's QRCodeEncoder ("PINEA-QR-TEST")
# and DICT_APRILTAG_36h11 marker 7. No OpenCV dependency on the board.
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
# Synthetic EAN-13 2000000000008. The leading 2 specifies LLGGLG parity.
BAR = "101" + "".join("0001101" if c == "L" else "0100111" for c in "LLGGLG")
BAR += "01010" + "1110010" * 5 + "1001000" + "101"


def pixels(rows, scale):
    x = (640 - len(rows[0]) * scale) // 2
    y = (480 - len(rows) * scale) // 2
    page = bytearray(b"\xff" * (640 * 480 * 3))
    for r, bits in enumerate(rows):
        line = b"".join((b"\0" if b == "1" else b"\xff") * (scale * 3) for b in bits)
        for k in range(scale):
            pos = ((y + r * scale + k) * 640 + x) * 3
            page[pos : pos + len(line)] = line
    return bytes(page)


class NativeSymbols(unittest.TestCase):
    def detect(self, mode, rows, scale):
        from maix import image

        frame = image.from_bytes(640, 480, image.Format.FMT_RGB888, pixels(rows, scale), copy=True)
        adapter = QrAdapter()
        self.addCleanup(adapter.close)
        adapter._camera = SimpleNamespace(read=lambda: frame, close=lambda: None)
        adapter._image = image
        adapter._mode = mode
        event = adapter.read()
        self.assertIsNotNone(event)
        self.assertEqual(event[0], "frame")
        self.assertEqual(len(adapter._hits), 1)
        self.assertIsNotNone(adapter.media("@camera", 400, 300))
        return adapter._hits[0][1]

    def test_qr(self):
        self.assertTrue(self.detect("qr", QR, 12) == b"PINEA-QR-TEST")

    def test_tag(self):
        packet = self.detect("tag", TAG, 32)
        self.assertTrue(len(packet) == 11 and int.from_bytes(packet[1:3], "little") == 7)

    def test_bar(self):
        self.assertTrue(self.detect("bar", (BAR,) * 40, 3) == b"2000000000008")


if __name__ == "__main__":
    unittest.main(verbosity=2)
