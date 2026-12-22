"""Desktop and MiniCPM Go companion art. No sensors or services."""

from functools import lru_cache
import json
from math import cos, radians, sin
import os
from pathlib import Path
import tempfile
from PIL import Image, ImageDraw

CAT, YUEXIN, NAIWA = 3, 4, 5
NAMES = ("榛果", "白露", "薄荷", "团子", "月薪喵", "奶娃")
_COUNT = len(NAMES)
_INK = "#151518"
_FUR = "#F9F9F9"
_WARM = "#FFF79F"
_BLUSH = "#F3AEC0"
_SHADE = "#DCDDE0"


def get_skin(path, default=0):
    """Read the tiny shared preference. The caller may supply a legacy fallback."""
    try:
        p = Path(path)
        if not p.is_symlink() and p.is_file() and p.stat().st_size <= 128:
            with p.open("rb") as f:
                data = json.loads(f.read(129))
            value = data.get("skin") if isinstance(data, dict) else None
            if type(value) is int and 0 <= value < _COUNT:
                return value
    except (OSError, ValueError, RecursionError):
        pass
    return default


def set_skin(path, skin):
    """Update only the selected species. Never overwrite parked Go progress."""
    if type(skin) is not int or not 0 <= skin < _COUNT:
        return False
    p = Path(path)
    tmp = None
    try:
        if p.is_symlink():
            return False
        with tempfile.NamedTemporaryFile(
            mode="w", dir=p.parent, prefix=".skin-", delete=False
        ) as f:
            tmp = Path(f.name)
            json.dump({"skin": skin}, f, separators=(",", ":"))
        os.replace(tmp, p)
        return True
    except OSError:
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        return False


# Unit circle and cubic weights are shared by every pose. The skeleton moves
# in a 104 x 124 coordinate system and is rasterized just once per cache miss.
_OVAL = tuple((cos(i * 3.141592654 / 16), sin(i * 3.141592654 / 16)) for i in range(32))
_CUBIC = tuple(
    ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * t * t * (1 - t), t**3)
    for t in (j / 8 for j in range(1, 9))
)


class _Ink:
    def __init__(self, size):
        self.scale = max(1.5, min(3.0, 2.3 * min(size[0] / 104, size[1] / 124)))
        self.im = Image.new("RGBA", (round(self.scale * 104), round(self.scale * 124)))
        self.d = ImageDraw.Draw(self.im)
        self.place()

    def place(self, x=0, y=0, degrees=0, stretch=1):
        # Rotation about the head centre, keeping body and tail independent.
        a = radians(degrees)
        self.c = cos(a) * self.scale
        self.s = sin(a) * self.scale
        self.h = stretch
        self.x = (52 + x) * self.scale
        self.y = (54 + y) * self.scale

    def xy(self, x, y):
        x -= 52
        y = (y - 54) * self.h
        return round(self.x + x * self.c - y * self.s), round(self.y + x * self.s + y * self.c)

    def path(self, start, *segments, fill=None, stroke=_INK, width=2.0, closed=True):
        x, y = start
        out = [self.xy(x, y)]
        for line in segments:
            if len(line) == 2:
                x, y = line
                out.append(self.xy(x, y))
            else:
                a, b, c, d, e, f = line
                for p, q, r, t in _CUBIC:
                    out.append(
                        self.xy(p * x + q * a + r * c + t * e, p * y + q * b + r * d + t * f)
                    )
                x, y = e, f
        if fill:
            self.d.polygon(out, fill)
        if stroke:
            if closed:
                out.append(out[0])
            self.d.line(out, fill=stroke, width=max(1, round(width * self.scale)), joint="curve")

    def oval(self, x, y, rx, ry, color, stroke=None, width=1):
        out = [self.xy(x + u * rx, y + v * ry) for u, v in _OVAL]
        self.d.polygon(out, fill=color)
        if stroke:
            self.d.line(
                out + [out[0]], fill=stroke, width=max(1, round(self.scale * width)), joint="curve"
            )

    def heart(self, x, y, r, color):
        self.path(
            (x, y + r),
            (x - 2 * r, y - r * 0.2, x - r * 0.6, y - r * 1.6, x, y - r * 0.53),
            (x + r * 0.6, y - r * 1.6, x + 2 * r, y - r * 0.2, x, y + r),
            fill=color,
            stroke=None,
        )

    def twinkle(self, x, y, r):
        self.path(
            (x, y - r),
            (x + 0.24 * r, y - 0.25 * r),
            (x + 0.83 * r, y),
            (x + 0.24 * r, y + 0.25 * r),
            (x, y + r),
            (x - 0.24 * r, y + 0.25 * r),
            (x - 0.83 * r, y),
            (x - 0.24 * r, y - 0.25 * r),
            fill="#FFE98A",
            stroke="#B78230",
            width=0.9,
        )


def _eye(p, side, pose, f, blink, blink_y, look):
    a = 52 + side * 20
    b = 55.5
    if pose in ("angry", "error"):

        def at(x, y):
            return (52 + side * x, y)

        def curve(*pts):
            return tuple(52 + side * x if i % 2 == 0 else x for i, x in enumerate(pts))

        p.path(
            at(3, 54),
            curve(4, 45, 12, 51, 34, 44),
            curve(42, 43, 39, 61, 32, 66),
            curve(23, 75, 0, 70, 3, 54),
            fill="#08090A",
            stroke=None,
        )
        p.path(
            at(34, 47),
            curve(40, 65, 23, 73, 10, 65),
            curve(24, 76, 43, 64, 34, 47),
            fill=_WARM,
            stroke=_WARM,
            width=0.8,
        )
        return
    if blink or (pose == "wink" and side == -1 and f in (1, 2, 3, 4, 5)):
        low = pose in ("sleep", "nap", "blink", "stretch", "nod")
        y = 57 if low else 59
        d = 8 if low else -13
        p.path((a - 12, y), (a - 6, y + d, a + 6, y + d, a + 12, y), closed=False, width=3)
        return
    rx = 17
    ry = (16.2 if pose == "surprise" else 15.0) * blink_y
    p.oval(a, b, rx, ry, "#07080A")
    p.oval(a, b + 1, rx - 2.3, ry * 0.88, _WARM)
    p.oval(a + look * 0.65 - side * 0.6, b - 0.5, rx - 3.6, ry * 0.87, "#060709")
    if pose == "heart":
        p.heart(a, b, 7.5, "#FF899F")
    else:
        p.oval(a - side * 6 + look, b - 6 * blink_y, 3.9, 3.55 * blink_y, "white")
        if pose in ("surprise", "highfive", "play"):
            p.oval(a + side * 5, b + 5 * blink_y, 1.8, 1.5, "white")


def _head(p, pose, f, step):
    flat = pose in ("angry", "error", "tilt", "nap", "sleep", "shy")
    # Left and right ears flick at distinct phases.
    l = (0, 0, 1, 3, 2, 0, 0, 0)[f]
    r = (0, 0, 0, 0, 0, 2, 1, 0)[f]
    if flat:
        p.path(
            (11, 37),
            (4, 26, 5, 9, 17, 14),
            (29, 19, 31, 14, 43, 16),
            (63, 17, 64, 14, 75, 16),
            (88, 17, 90, 11, 94, 15),
            (101, 19, 96, 31, 93, 37),
            (105, 64, 85, 82, 60, 81),
            (36, 83, 0, 78, 11, 37),
            fill=_FUR,
        )
    else:
        p.path(
            (28, 31),
            (30, 20, 38, 3 + l, 41, 5 + l),
            (45, 5 + l, 48, 19, 49, 23),
            (52, 22, 54, 22, 56, 23),
            (58, 15, 60, 5 + r, 64, 5 + r),
            (69, 6 + r, 76, 20, 78, 31),
            (104, 45, 97, 72, 74, 79),
            (64, 82, 37, 83, 24, 76),
            (3, 66, 5, 43, 28, 31),
            fill=_FUR,
        )
        p.path(
            (31, 28),
            (33, 22, 38, 9 + l, 41, 8 + l),
            (43, 8 + l, 45, 19, 46, 23),
            (42, 23, 35, 25, 31, 28),
            fill=_BLUSH,
            stroke=None,
        )
        p.path(
            (59, 23),
            (60, 18, 62, 8 + r, 64, 8 + r),
            (67, 8 + r, 72, 20, 75, 28),
            (69, 24, 65, 23, 59, 23),
            fill=_BLUSH,
            stroke=None,
        )
        p.path((42, 23), (47, 22, 52, 23, 55, 24), closed=False, width=1.4)
    # Soft bounce light along the jaw, with a gap above the neck.
    p.path((16, 63), (20, 76, 39, 80, 48, 79), (29, 78, 22, 72, 16, 63), fill=_SHADE, stroke=None)
    p.path((62, 79), (76, 78, 86, 74, 89, 63), (83, 73, 74, 76, 62, 79), fill=_SHADE, stroke=None)
    p.path((49, 78), (56, 78), (56, 83), (49, 83), fill=_FUR, stroke=None)
    blink = (
        pose in ("sleep", "nap", "stretch", "joy", "hug")
        or pose == "blink"
        and f in (3, 4)
        or pose == "nod"
        and f in (4, 5)
    )
    blink_y = 0.43 if pose == "blink" and f in (2, 5) else 1.0
    for side in (-1, 1):
        _eye(
            p,
            side,
            pose,
            f,
            blink,
            blink_y,
            1.8 * step if pose in ("busy", "review", "tilt", "idle") else 0,
        )
        if pose in ("shy", "heart", "hug", "wink", "joy", "dance", "done", "wave", "wake"):
            p.oval(52 + side * 27, 71, 5.5, 2.3, "#FCB8C7")
    if pose in ("talk", "eat", "surprise"):
        p.oval(52, 69, 3.5, 2.7 + (1.8 if f % 2 or pose == "surprise" else 0), "#E78A99", _INK, 1.7)
    if pose in ("joy", "wave", "wink", "hug", "heart", "dance", "done"):
        p.path(
            (47, 67), (49, 71, 51, 69, 52, 67), (54, 70, 56, 70, 58, 67), width=1.55, closed=False
        )


def _draw(pose, frame, size):
    f = frame % 8
    p = _Ink(size)
    step = (0, 0.71, 1, 0.71, 0, -0.71, -1, -0.71)[f]
    t = (0, 0.14, 0.51, 0.9, 1, 0.9, 0.51, 0.14)[f]
    breathe = 1.75 * t
    tilt = pose == "tilt"
    dance = pose in ("dance", "play")
    asleep = pose in ("sleep", "nap")
    angry = pose in ("angry", "error")
    hop = round(t * (8 if pose in ("joy", "wake", "play", "dance", "surprise") else 0))
    lean = 5 * step if dance else (-3 * t if pose == "stretch" else 0)
    # Ground stays put while the feet and tail lift on a hop.
    p.oval(49, 119, 30 - hop, 2.6, (35, 44, 58, 48))
    p.place(lean * 0.4, -hop)
    p.path(
        (26, 70),
        (19, 76, 18, 104, 20, 111),
        (20, 118, 29, 121, 36, 117),
        (41, 117, 44, 116, 47, 116),
        (51, 123, 58, 120, 60, 117),
        (66, 122, 74, 116, 75, 110),
        (78, 97, 82, 88, 81, 73),
        fill=_FUR,
        closed=False,
    )
    p.path(
        (68, 117),
        (75, 106, 69, 89, 71, 84),
        (79, 82),
        (77, 108, 76, 113, 68, 117),
        fill=_SHADE,
        stroke=None,
    )
    p.path(
        (26, 94), (23, 111, 24, 115, 33, 117), (19, 118, 19, 104, 26, 94), fill=_SHADE, stroke=None
    )
    tail = 7 * step
    p.path(
        (24, 103),
        (14, 95 + tail, 8, 110 + tail, 16, 113 + tail),
        (21, 116 + tail, 26, 118, 31, 117),
        (39, 114, 35, 104, 28, 105),
        fill=_FUR,
    )
    p.path(
        (17, 105 + tail),
        (17, 112 + tail, 21, 113 + tail, 24, 114),
        (15, 112 + tail, 14, 109 + tail, 17, 105 + tail),
        fill=_SHADE,
        stroke=None,
    )
    p.path((30, 103), (23, 102, 21, 110, 27, 114), width=1.3, closed=False)
    if pose == "stretch":
        for x in (43, 65):
            p.oval(x, 114, 8, 6, _FUR, _INK, 1.8)
    angle = (
        18 * t
        if tilt
        else 8 * step
        if dance
        else -6 * t
        if pose == "wink"
        else -4
        if asleep
        else -3 * step
        if pose in ("wave", "wake", "joy")
        else 0.7 * step
    )
    rise = (
        6
        if asleep
        else 3 * t
        if angry
        else 8 * t
        if pose == "nod"
        else 8
        if pose == "stretch"
        else -breathe
    )
    p.place(
        lean * 0.8 - 4.4 * t * tilt,
        rise - hop + 7 * t * tilt,
        angle,
        0.92 if asleep else 0.95 if hop else 1,
    )
    # Prevent the tips of upright ears from leaving the frame on a jump.
    if hop:
        p.y += hop * p.scale * 0.76
    _head(p, pose, f, step)
    p.place(lean * 0.5, -hop)
    if pose in ("wake", "wave", "highfive", "dance", "play", "done") or pose == "joy":
        for side in (-1, 1) if dance or pose == "joy" else (1,):
            x = 50 + side * (30 + step * 5)
            y = 83 - (6 * t if pose == "highfive" else 3 * step * side)
            p.path(
                (x - side * 16, 95),
                (x - side * 10, y + 4, x - side * 8, y - 10, x, y - 9),
                (x + side * 12, y - 7, x + side * 9, y + 13, x - side * 11, 101),
                fill=_FUR,
                closed=False,
            )
            p.oval(x, y + 2, 3.3, 2.6, "#FFADC0")
            for dx in (-3, 0, 3):
                p.oval(x + dx, y - 2, 1.1, 1.15, "#FFADC0")
    if pose in ("hug", "heart", "shy", "eat", "busy"):
        y = 77 + 2 * step if pose == "shy" else 89 + 2 * step
        if pose in ("hug", "heart"):
            p.heart(52, 96, 13, "#ED617E")
        if pose == "eat":
            p.oval(52, y - 3, 9, 10, "#DE9348", _INK, 1.5)
            p.oval(52, y - 10, 10, 3, "#864D31", _INK, 1.1)
        for side in (-1, 1):
            x = 52 + side * (17 if pose == "shy" else 11)
            p.path(
                (x + side * 7, 101),
                (x + side * 17, y - 15, x - side * 13, y - 11, x - side * 5, y + 5),
                (x, y + 13),
                fill=_FUR,
                closed=False,
            )
    p.place()
    if asleep:
        for a, b, s in ((78, 5 + 3 * t, 6), (89, 2 + t, 5)):
            p.path(
                (a, b),
                (a + s, b),
                (a, b + s),
                (a + s, b + s),
                stroke="#57609C",
                width=1.8,
                closed=False,
            )
    elif angry:
        x = 82 + 2 * step
        for sign in (-1, 1):
            for k in (-1, 1):
                p.path(
                    (x + sign * 7, 8 + k * 1.6),
                    (x + sign * 2.4, 8 + k * 2.3),
                    (x + sign * 1.5, 8 + k * 6),
                    stroke="#E6545F",
                    width=2,
                    closed=False,
                )
    elif pose in ("surprise", "review"):
        p.oval(89, 15, 10, 10, "#FFB140" if pose == "review" else "#F16D5D", _INK, 1.3)
        p.path((89, 9), (89, 16), width=2.8, stroke="white", closed=False)
        p.oval(89, 20, 1.45, 1.45, "white")
    elif pose in ("wake", "dance", "play", "done", "highfive"):
        p.twinkle(13, 20 + 5 * step, 6)
        p.twinkle(90, 18 - 3 * step, 5)
    elif pose in ("wink", "joy", "hug", "heart"):
        p.heart(86, 16 - 5 * step, 7, "#EF6682")
        p.heart(12, 24 + 3 * step, 4.3, "#FC9CB1")
    elif pose in ("busy", "talk"):
        for i in range(3):
            x = 82 + 6 * i
            p.path((x, 22), (x, 17 - (f + 2 * i) % 6), width=3.4, stroke="#0E9887", closed=False)
    return p.im.resize(size, Image.Resampling.LANCZOS)


POSES = (
    "idle",
    "tilt",
    "angry",
    "blink",
    "wink",
    "wave",
    "highfive",
    "hug",
    "heart",
    "shy",
    "stretch",
    "nod",
    "surprise",
    "dance",
    "busy",
    "talk",
    "nap",
    "wake",
    "done",
    "joy",
    "sleep",
    "eat",
    "error",
    "review",
    "play",
)
BASE = (95, 110)
LARGE = (164, 190)
# Consecutive banks in the indexed file. Keep normal desktop animation at
# native resolution. The two larger banks are only read in Go's pet room.
BANKS = ((CAT, BASE), (YUEXIN, BASE), (NAIWA, BASE), (YUEXIN, LARGE), (NAIWA, LARGE))
_SHEET = Path(__file__).with_suffix(".rgbz")


def _signature():
    # Changing the drawing or order invalidates the baked frames automatically.
    import zlib

    data = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    return b"PET2" + zlib.crc32(data).to_bytes(4, "little")


@lru_cache(maxsize=1)
def _offsets():
    import struct

    try:
        count = len(BANKS) * len(POSES) * 8 + 1
        with _SHEET.open("rb") as f:
            if f.read(8) != _signature():
                return ()
            buf = f.read(4 * count)
        if len(buf) != 4 * count:
            return ()
        offsets = struct.unpack("<%dI" % count, buf)
        if offsets[0] != 8 + len(buf) or offsets[-1] != _SHEET.stat().st_size:
            return ()
        return offsets
    except OSError:
        return ()


def _baked(pose, f, bank=0):
    """Random access to one compressed RGBA frame. No sheet held in memory."""
    import zlib

    offsets = _offsets()
    if not offsets or pose not in POSES or not 0 <= bank < len(BANKS) or not 0 <= f < 8:
        return
    i = 8 * (bank * len(POSES) + POSES.index(pose)) + f
    start, end = offsets[i : i + 2]
    size = BANKS[bank][1]
    n = 4 * size[0] * size[1]
    if not 0 < end - start <= n + 128:
        return
    try:
        with _SHEET.open("rb") as stream:
            stream.seek(start)
            data = stream.read(end - start)
        codec = zlib.decompressobj()
        raw = codec.decompress(data, n + 1)
        if codec.eof and len(raw) == n and not codec.unused_data:
            return Image.frombytes("RGBA", size, raw)
    except (OSError, zlib.error):
        return


@lru_cache(maxsize=16)
def cat(pose, frame, level=1, size=BASE):
    """Return shared RGBA. Callers paste the result without mutating it."""
    return companion(CAT, pose, frame, level, size)


@lru_cache(maxsize=10)
def companion(skin, pose, frame, level=1, size=BASE):
    """Shared immutable RGBA sprite, sized without stretching its silhouette."""
    f = frame % 8
    w, h = size
    dims = (max(1, min(w, round(h * 95 / 110))), max(1, min(h, round(w * 110 / 95))))
    if pose == "rest":
        pose = "sleep"
    if pose not in POSES:
        pose = "idle"
    if skin in (YUEXIN, NAIWA):
        bank = BANKS.index((skin, LARGE if dims[0] > BASE[0] else BASE))
        im = _baked(pose, f, bank)
    else:
        im = _baked(pose, f) if dims[0] <= 95 else None
    if im is None:
        im = _draw(pose, f, dims)
    elif dims != im.size:
        im = im.resize(dims, Image.Resampling.LANCZOS)
    if level >= 2:
        x, y = round(0.14 * dims[0]), round(0.67 * dims[1])
        r = max(2, round((0.06 if level >= 4 else 0.04) * dims[0]))
        d = ImageDraw.Draw(im)
        d.polygon(
            [
                (x, y - r),
                (x + 1, y - 1),
                (x + r, y),
                (x + 1, y + 1),
                (x, y + r),
                (x - 1, y + 1),
                (x - r, y),
                (x - 1, y - 1),
            ],
            "#FFE98A",
            "#C88719",
        )
    if size != dims:
        tile = Image.new("RGBA", size)
        tile.paste(im, ((w - dims[0]) // 2, (h - dims[1]) // 2))
        im = tile
    return im
