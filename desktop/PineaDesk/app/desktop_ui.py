"""Pure Pillow surface for PineaDesk. No device access or application execution."""

from datetime import datetime
from functools import lru_cache
import math
import os
import hashlib
from pathlib import Path
import stat
import zlib
from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 640, 480
PAGE_SIZE = 8
# One RGBA icon plane per page, shared by all themes. The dock never scrolls.
GRID_TOP, GRID_END = 122, 387
GRID = (WIDTH, GRID_END - GRID_TOP)
DOCK = (WIDTH, HEIGHT - GRID_END)
ICON_BYTES = GRID[0] * GRID[1] * 4
INK, MUTED = "#132E3B", "#536E7B"
PAGE, PAPER = "#F0F5F6", "#FFFFFF"
TEAL, SOFT = "#087666", "#D4F4E7"
BLUE, CLOUD = "#215993", "#DBEAFE"
AMBER, HONEY = "#984B10", "#FFE9C8"
PRIORITY = {"minicpm_go": 0, "benchmark": 1}
RESAMPLE = Image.Resampling.LANCZOS

# Clock sky, far sky, low sky, sunlight, far ridge, middle ridge, trees, foreground.
SCENES = (
    ("#FFF2E0", "#FDBA9D", "#FFEACC", "#FFF7CE", "#DF9491", "#BB797C", "#755C76", "#544D69"),
    ("#E2F9F5", "#90D8EE", "#C8F1E7", "#FFE6A1", "#83B7CA", "#54A6A8", "#218585", "#1D676D"),
    ("#FFF3DC", "#FDA570", "#FFC997", "#FFF2C2", "#DC8770", "#AB6768", "#72566A", "#4E4760"),
    ("#0D2E46", "#1C4363", "#477594", "#FFF1B5", "#36597B", "#234863", "#123852", "#0B283D"),
)


def _typeface():
    for file in (
        os.getenv("PINEADESK_FONT"),
        os.getenv("GO_FONT"),
        "/maixapp/share/font/SourceHanSansCN-Regular.otf",
        r"C:\Windows\Fonts\msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if file and Path(file).is_file():
            return file
    return None


FONT = _typeface()


@lru_cache(maxsize=18)
def _font(size):
    if FONT:
        return ImageFont.truetype(FONT, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _clean(s):
    return " ".join(str(s or "")[:512].replace("\x00", "").split())


def _fit(message, width, font):
    if width is None or font.getlength(message) <= width:
        return message
    i, j = 0, len(message)
    while i < j:
        mid = (i + j + 1) // 2
        if font.getlength(message[:mid] + "…") <= width:
            i = mid
        else:
            j = mid - 1
    return message[:i] + "…"


@lru_cache(maxsize=18)
def _meter_piece(token):
    # White alpha only. A hot value can change colour without keeping a
    # second copy or painting over the edge of an adjacent label.
    f = _font(21)
    advance = f.getlength(token)
    mask = Image.new("L", (int(advance) + 10, 44))
    ImageDraw.Draw(mask).text(
        (4, 22), token, font=f, anchor="lm", fill=255, stroke_width=1, stroke_fill=255
    )
    return advance, mask


def _meter(im, x, y, value, color, width):
    number, sep, unit = value.partition(" ")
    if (
        not sep
        or unit not in ("MiB", "GHz", "°C", "Hz")
        or not 1 <= len(number) <= 6
        or any(c not in "0123456789." for c in number)
    ):
        return False
    parts = [_meter_piece(c) for c in number]
    parts.append(_meter_piece(" " + unit))
    length = sum(w for w, _ in parts)
    if length > width:
        return False
    left = x - length * 0.5
    for advance, mask in parts:
        im.paste(color, (round(left) - 4, y - 22, round(left) - 4 + mask.width, y + 22), mask)
        left += advance
    return True


@lru_cache(maxsize=10)
def _meter_status(label):
    # Only short, fixed system status labels enter this bounded cache.
    f = _font(16)
    mask = Image.new("L", (404, 40))
    ImageDraw.Draw(mask).text((400, 20), _fit(label, 396, f), font=f, anchor="rm", fill=255)
    return mask


def _text(draw, x, y, msg, size, color=INK, width=None, anchor="lm", strong=False, *, meter=None):
    if meter is not None:
        if size == 16 and anchor == "rm":
            meter.paste(color, (x - 400, y - 20, x + 4, y + 20), _meter_status(_clean(msg)))
            return
        if _meter(meter, x, y, msg, color, width):
            return
    f = _font(size)
    line = _fit(_clean(msg), width, f)
    draw.text(
        (x, y), line, fill=color, font=f, anchor=anchor, stroke_width=int(strong), stroke_fill=color
    )


def _center(d, x, y, msg, size, color=INK, width=None, strong=False):
    _text(d, x, y, msg, size, color, width, "mm", strong)


def _wrap(d, msg, y, width=520, rows=3, size=19):
    f = _font(size)
    remaining = _clean(msg)
    for row in range(rows):
        if not remaining:
            return
        part = _fit(remaining, width, f)
        if row < rows - 1 and part.endswith("…") and part != remaining:
            part = part[:-1]
        _center(d, 320, y + row * (size + 9), part, size, MUTED, width)
        remaining = remaining[len(part) :].strip()


@lru_cache(maxsize=30)
def _rounded(w, h, radius):
    # Only corners need antialiasing. Bound the expensive 2x filter on large panels.
    side = radius + 5
    if min(w, h) > side * 2 + 12 and w * h > 14000:
        tile = _rounded(2 * side + 10, 2 * side + 10, radius)
        out = Image.new("L", (w, h), 255)
        for i in (0, 1):
            for j in (0, 1):
                x, y = i * (tile.width - side), j * (tile.height - side)
                out.paste(tile.crop((x, y, x + side, y + side)), (i * (w - side), j * (h - side)))
        return out
    mask = Image.new("L", (w * 2, h * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), radius * 2, fill=255)
    return mask.resize((w, h), RESAMPLE)


def _box(canvas, rect, color=PAPER, radius=20, lift=False):
    x, y, right, bottom = rect
    w, h = right - x, bottom - y
    mask = _rounded(w, h, radius)
    if lift:
        canvas.paste("#DCE6E9", (x, y + 2, right, bottom + 2), mask)
    canvas.paste(color, rect, mask)


def _gradient(w, h, a, b, c, d):
    img = Image.new("RGB", (2, 2), a)
    dots = ImageDraw.Draw(img)
    for p, col in (((1, 0), b), ((0, 1), c), ((1, 1), d)):
        dots.point(p, fill=col)
    return img.resize((w, h), Image.Resampling.BILINEAR)


def _paint_sky(style):
    """Paint a mountain lake once per day phase. The public tile cache can supply it."""
    if 0 <= style < len(SCENES):
        key = _sheet_key([], style, 0)
        pre = _packed(
            Path(__file__).resolve().parent / "tiles" / ("sky-" + str(style) + ".rgbz"),
            (WIDTH, HEIGHT),
            key,
        )
        if pre:
            return pre
    left, sky, low, sun, far, ridge, trees, front = SCENES[style]
    im = Image.new("RGB", (2 * WIDTH, 2 * HEIGHT))
    im.paste(_gradient(1280, 420, left, sky, low, sun if style != 3 else low), (0, 0))
    d = ImageDraw.Draw(im)

    def poly(points, color):
        d.polygon([(round(x * 2), round(y * 2)) for x, y in points], fill=color)

    def hill(points, color):
        poly([*points, (640, 480), (0, 480)], color)

    def circle(x, y, r, color):
        d.ellipse(((x - r) * 2, (y - r) * 2, (x + r) * 2, (y + r) * 2), fill=color)

    def pine(x, y, h, color):
        d.line(
            (round(x * 2), round(2 * y - h), round(x * 2), round(2 * y)),
            fill=color,
            width=max(1, round(h * 0.09)),
        )
        for k in range(4):
            a = h * (0.105 + 0.028 * k)
            b = y - h * (0.62 - 0.16 * k)
            poly([(x - a, b), (x, b - 0.38 * h), (x + a, b), (x, b - 0.035 * h)], color)

    if style == 3:
        for i in range(105):
            circle(
                (i * 137 + i * i * 19) % 639,
                (i * 43 + i * i * 13) % 162,
                1 if i % 9 == 0 else 0.5,
                "#B6D6F5",
            )
        circle(315, 138, 23, sun)
        circle(324, 131, 21, "#436784")
    else:
        circle(318, 145, 27, sun)
        for x, y, w in (
            (142, 105, 40),
            (346, 113, 68),
            (75, 119, 89),
            (282, 129, 42),
            (415, 86, 60),
        ):
            poly(
                [
                    (x, y),
                    (x + w * 0.3, y - 2),
                    (x + w * 0.45, y - 5),
                    (x + w * 0.6, y - 4),
                    (x + w * 0.72, y - 2),
                    (x + w, y),
                ],
                "#FFF9E9",
            )
    hill(
        [
            (0, 96),
            (52, 126),
            (98, 108),
            (141, 127),
            (183, 96),
            (195, 95),
            (215, 112),
            (231, 118),
            (302, 164),
            (327, 167),
            (401, 119),
            (426, 127),
            (474, 95),
            (505, 111),
            (522, 106),
            (583, 137),
            (640, 82),
        ],
        far,
    )
    snow = "#92B0CC" if style == 3 else "#FFFAEE"
    poly(
        [
            (154, 117),
            (183, 96),
            (195, 95),
            (215, 112),
            (231, 118),
            (207, 111),
            (195, 113),
            (190, 104),
            (182, 110),
            (181, 105),
            (170, 112),
            (171, 108),
        ],
        snow,
    )
    poly(
        [
            (439, 118),
            (474, 95),
            (505, 111),
            (484, 107),
            (479, 110),
            (470, 103),
            (463, 112),
            (462, 107),
        ],
        snow,
    )
    hill(
        [
            (0, 114),
            (58, 142),
            (77, 140),
            (129, 156),
            (171, 130),
            (197, 143),
            (247, 138),
            (281, 159),
            (342, 171),
            (361, 162),
            (401, 159),
            (470, 122),
            (510, 151),
            (549, 136),
            (574, 142),
            (640, 106),
        ],
        ridge,
    )
    hill(
        [
            (0, 136),
            (42, 154),
            (76, 145),
            (163, 175),
            (213, 172),
            (307, 189),
            (352, 179),
            (389, 186),
            (495, 150),
            (523, 155),
            (578, 126),
            (640, 115),
        ],
        trees,
    )
    hill(
        [
            (0, 162),
            (58, 175),
            (104, 159),
            (152, 184),
            (205, 177),
            (321, 198),
            (390, 193),
            (458, 178),
            (512, 182),
            (580, 157),
            (640, 140),
        ],
        front,
    )
    # A common ridge crosses the full frame before SKY_END. Nothing below
    # the split depends on the selected theme, down to the antialias margin.
    hill(
        [
            (0, 169),
            (116, 193),
            (164, 190),
            (258, 202),
            (329, 206),
            (419, 191),
            (449, 193),
            (521, 180),
            (569, 177),
            (640, 156),
        ],
        "#1D505D",
    )
    for i in range(128):
        x = i * 5 + 2
        y = 212 - ((x - 314) / 51) ** 2
        pine(x, y, 4 + (i * 37) % 13, "#1D505D")
    hill(
        [
            (0, 189),
            (61, 187),
            (146, 207),
            (210, 208),
            (279, 218),
            (326, 224),
            (397, 215),
            (419, 204),
            (501, 206),
            (581, 176),
            (640, 171),
        ],
        "#144153",
    )
    # Water, shorelines, and a narrow path of light between the two icon columns.
    im.paste(_gradient(1280, 478, "#2E797F", "#4D9995", "#0B3549", "#143953"), (0, 482))
    for i in range(115):
        y = 243 + (i * 57) % 118
        x = (i * 127 + i * i * 7) % 640
        w = 4 + i % 27
        d.line(
            (x * 2, y * 2, (x + w) * 2, y * 2), fill="#4B8F93" if y < 310 else "#296574", width=1
        )
    for i in range(35):
        y = 244 + (i * 11) % 84
        x = 307 + ((i * 37) % 25) - 12
        w = 4 + (i * 53) % 17
        d.line(
            (2 * x, 2 * y, 2 * (x + w), 2 * y), fill="#97C7BB" if i % 4 == 0 else "#67B2AD", width=2
        )
    poly([(0, 217), (80, 209), (154, 230), (205, 231), (294, 244), (0, 246)], "#0E3347")
    poly([(640, 208), (547, 221), (491, 218), (452, 233), (374, 242), (640, 249)], "#0E3347")
    poly([(640, 206), (496, 246), (447, 250), (375, 269), (479, 272), (641, 274)], "#123F50")
    poly([(0, 233), (126, 246), (172, 268), (246, 279), (277, 292), (0, 297)], "#153E50")
    for i in range(55):
        x = 4 + i * 4
        pine(x, 255 + x * 0.13, 9 + (i * 23) % 20, "#153E50")
        pine(640 - x, 242 + x * 0.13, 6 + (i * 13) % 18, "#123F50")
    hill(
        [
            (0, 245),
            (82, 301),
            (130, 326),
            (211, 347),
            (282, 363),
            (343, 359),
            (402, 347),
            (487, 317),
            (520, 322),
            (573, 296),
            (640, 285),
        ],
        "#103346",
    )
    for i in range(64):
        x = 1 + i * 10
        pine(x, 377 - ((x - 319) / 35) ** 2, 16 + (i * 5) % 22, "#103346")
    hill(
        [
            (0, 311),
            (88, 346),
            (185, 378),
            (286, 395),
            (360, 397),
            (440, 386),
            (545, 351),
            (640, 316),
        ],
        "#0C2B3C",
    )
    for x, y, h in (
        (0, 373, 138),
        (23, 358, 94),
        (47, 365, 66),
        (78, 391, 104),
        (125, 400, 52),
        (161, 401, 73),
        (459, 401, 81),
        (497, 390, 66),
        (557, 394, 93),
        (589, 373, 106),
        (620, 367, 151),
        (639, 374, 103),
    ):
        pine(x, y, h, "#0C2B3C")
    return im.resize((WIDTH, HEIGHT), RESAMPLE)


def _icon_key(entry_id, name, path):
    hint = (entry_id + " " + name + " " + Path(path).stem).lower()
    if entry_id in PRIORITY:
        return "voice" if entry_id == "minicpm_go" else "speed"
    hints = (
        ("store", ("app_store", "应用商店")),
        ("update", ("modelbest_update", "固件更新", "系统更新")),
        ("chat", ("map_omni", "实时对话", "local_chat")),
        ("speaker", ("map_voxcpm", "语音合成")),
        ("wifi", ("wifi", "网络", "热点", "wlan")),
        ("gear", ("setting", "设置", "config")),
        ("speed", ("跑分", "bench")),
        ("scan", ("二维码", "扫码", "qrcode", "barcode", "scan")),
        ("camera", ("camera", "相机", "拍照")),
        ("ocr", ("ocr", "文字", "文档", "文本")),
        ("voice", ("voice", "omni", "voxcpm", "speech", "语音", "声音", "mic", "音频")),
        ("photo", ("photo", "album", "gallery", "picture", "相册", "图片")),
        ("face", ("face", "人脸", "表情")),
        ("focus", ("detect", "tracking", "检测", "分类", "识别", "目标")),
        ("eye", ("vision", "视觉", "眼睛", "看图")),
        ("folder", ("file", "folder", "文件", "资源")),
        ("play", ("movie", "video", "player", "播放", "录像", "视频")),
        ("clock", ("clock", "计时", "时钟", "闹钟")),
        ("cube", ("imu", "orientation", "姿态", "陀螺")),
        ("terminal", ("terminal", "shell", "console", "终端")),
        ("pine", ("launcher", "桌面")),
    )
    return next((kind for kind, terms in hints if any(t in hint for t in terms)), "initial")


# Icons with a missing bitmap, including those with only Lottie JSON, stay local.
PALETTE = (
    ("#247CC5", "#28B4BD"),
    ("#6555B8", "#B083EB"),
    ("#09887F", "#31BC96"),
    ("#E46846", "#F8AD59"),
    ("#3D5374", "#7791B0"),
    ("#4767C7", "#6DABF8"),
    ("#AF426A", "#E88982"),
    ("#8B531A", "#D59F4B"),
)
COLOR = dict(
    gear=4,
    speed=3,
    scan=0,
    camera=4,
    ocr=3,
    voice=2,
    photo=5,
    face=1,
    speaker=1,
    chat=6,
    store=5,
    update=2,
    focus=2,
    eye=0,
    wifi=5,
    folder=7,
    play=6,
    clock=2,
    cube=1,
    terminal=4,
    pine=2,
)


def _symbol(d, key, color):
    """Icon geometry uses a fixed 128 px drawing grid, downsampled once."""

    def line(*points, width=7):
        d.line(points, fill=color, width=width, joint="curve")

    def ring(x, y, r, width=6):
        d.ellipse((x - r, y - r, x + r, y + r), outline=color, width=width)

    def border(x, y, right, bottom, radius=9):
        d.rounded_rectangle((x, y, right, bottom), radius, outline=color, width=6)

    def dot(x, y, r):
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)

    if key == "voice":
        for i, h in enumerate((20, 41, 64, 39, 23)):
            d.rounded_rectangle((29 + i * 16, 64 - h // 2, 37 + i * 16, 64 + h // 2), 4, fill=color)
    elif key == "store":
        border(31, 42, 97, 100, 10)
        d.arc((49, 24, 79, 60), 180, 360, fill=color, width=6)
        line((64, 57), (64, 84))
        line((50, 71), (64, 84), (78, 71))
    elif key == "update":
        d.arc((27, 27, 101, 101), 306, 582, fill=color, width=7)
        line((32, 25), (34, 48), (57, 46))
        line((64, 45), (64, 85))
        line((49, 59), (64, 44), (79, 59))
    elif key == "chat":
        line(
            (47, 90),
            (37, 90),
            (26, 80),
            (26, 43),
            (38, 32),
            (90, 32),
            (102, 43),
            (102, 80),
            (91, 90),
            (68, 90),
            (47, 103),
            (47, 90),
            width=6,
        )
        for x in (46, 64, 82):
            dot(x, 61, 5)
    elif key == "speaker":
        d.polygon(((28, 52), (42, 52), (65, 32), (65, 96), (42, 76), (28, 76)), fill=color)
        for radius in (24, 40):
            d.arc(
                (62 - radius, 64 - radius, 62 + radius, 64 + radius), 316, 404, fill=color, width=6
            )
    elif key == "speed":
        d.arc((24, 28, 104, 108), 150, 390, fill=color, width=8)
        for angle in (200, 230, 270, 310, 340):
            a = math.radians(angle)
            dot(round(64 + 29 * math.cos(a)), round(68 + 29 * math.sin(a)), 3)
        line((64, 68), (81, 50))
        dot(64, 68, 8)
        line((46, 91), (82, 91))
    elif key == "gear":
        ring(64, 64, 31, 8)
        ring(64, 64, 13)
        for i in range(8):
            a = i * math.pi / 4
            line(
                *[(round(64 + r * math.cos(a)), round(64 + r * math.sin(a))) for r in (27, 39)],
                width=13,
            )
    elif key == "camera":
        border(25, 40, 103, 96, 11)
        line((43, 40), (50, 30), (79, 30), (86, 40))
        ring(64, 68, 18)
        dot(91, 51, 3)
    elif key == "photo":
        border(26, 30, 102, 98, 12)
        line((29, 82), (49, 62), (62, 74), (74, 61), (100, 84))
        dot(75, 48, 7)
    elif key == "ocr":
        border(34, 24, 94, 104)
        for n in range(3):
            line((48, 45 + n * 18), (82 if n < 2 else 70, 45 + n * 18))
    elif key in ("scan", "focus"):
        for a in (-1, 1):
            for b in (-1, 1):
                line(
                    (64 + 16 * a, 64 + 36 * b),
                    (64 + 36 * a, 64 + 36 * b),
                    (64 + 36 * a, 64 + 16 * b),
                )
        if key == "focus":
            ring(64, 64, 15)
        else:
            for p in ((44, 44), (44, 71), (71, 44)):
                border(*p, p[0] + 13, p[1] + 13, 1)
            dot(78, 78, 6)
    elif key == "eye":
        line(
            (20, 64),
            (31, 51),
            (49, 41),
            (64, 39),
            (82, 43),
            (99, 55),
            (108, 64),
            (95, 78),
            (78, 87),
            (64, 89),
            (44, 84),
            (31, 76),
            (20, 64),
        )
        ring(64, 64, 15)
    elif key == "face":
        border(29, 29, 99, 99, 24)
        dot(51, 55, 4)
        dot(77, 55, 4)
        d.arc((45, 53, 83, 85), 23, 157, fill=color, width=6)
    elif key == "clock":
        ring(64, 64, 38)
        line((64, 38), (64, 65), (79, 75))
    elif key == "play":
        ring(64, 64, 38)
        d.polygon(((55, 44), (55, 84), (84, 64)), fill=color)
    elif key == "folder":
        line((27, 96), (27, 34), (53, 34), (62, 44), (102, 44), (102, 96), (27, 96))
        line((27, 57), (102, 57))
    elif key == "wifi":
        for r in (22, 39, 56):
            d.arc((64 - r, 91 - r, 64 + r, 91 + r), 222, 318, fill=color, width=8)
        dot(64, 91, 6)
    elif key == "terminal":
        line((33, 39), (54, 62), (33, 83))
        line((60, 86), (94, 86))
    elif key == "cube":
        line((64, 24), (100, 44), (100, 84), (64, 104), (28, 84), (28, 44), (64, 24))
        line((28, 44), (64, 64), (100, 44))
        line((64, 64), (64, 104))
    elif key == "pine":
        d.polygon(
            ((64, 20), (37, 63), (49, 63), (28, 90), (100, 90), (79, 63), (91, 63)), fill=color
        )
        line((64, 82), (64, 106), width=11)


def _generated(key, name, entry_id):
    shade = COLOR.get(key, sum(ord(c) for c in entry_id) % len(PALETTE))
    a, b = PALETTE[shade]
    im = _gradient(128, 128, b, a, b, a)
    d = ImageDraw.Draw(im)
    if key == "initial":
        _center(d, 64, 62, (name or entry_id or "?")[0].upper(), 63, PAPER, 102, True)
    else:
        _symbol(d, key, PAPER)
    im.putalpha(_rounded(128, 128, 33))
    return im


@lru_cache(maxsize=48)
def _icon(path, entry_id, name, side):
    """Decode only local, regular bitmaps of bounded size. Never interpret icon scripts."""
    if entry_id == "benchmark":
        return _generated("speed", name, entry_id).resize((side, side), RESAMPLE)
    path = str(path or "")
    p = Path(path)
    if (
        p.is_absolute()
        and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
        and path[:2] not in ("//", "\\\\")
    ):
        try:
            info = p.stat()
            if stat.S_ISREG(info.st_mode) and info.st_size <= 3 * 1024 * 1024:
                with Image.open(p) as src:
                    if max(src.size) <= 1536 and min(src.size) > 0:
                        src.thumbnail((side, side), RESAMPLE)
                        pic = src.convert("RGBA")
                        if pic.getbbox():
                            scale = side / max(pic.size)
                            sz = tuple(max(1, round(n * scale)) for n in pic.size)
                            if sz != pic.size:
                                pic = pic.resize(sz, RESAMPLE)
                            # White line art intended for a dark launcher vanishes on
                            # white tiles. Inspect alpha-weighted colour on the thumbnail.
                            r, g, b, coverage = pic.resize((1, 1), Image.Resampling.BOX).getpixel(
                                (0, 0)
                            )
                            light = (3 * r + 6 * g + b) // 10
                            if coverage < 208 or (coverage < 255 and light > 224):
                                if light >= 128 or entry_id.startswith("map_"):
                                    a, b = ("#36536F", "#132E45")
                                else:
                                    a, b = ("#E0F6F6", "#C3DDED")
                                plate = _gradient(side, side, a, b, a, b).convert("RGBA")
                                plate.putalpha(_rounded(side, side, side // 4))
                                # Keep the original proportions and leave an inset so
                                # line art doesn't overlap the rounded plate corners.
                                pic.thumbnail((side * 7 // 8, side * 7 // 8), RESAMPLE)
                                plate.alpha_composite(
                                    pic, ((side - pic.width) // 2, (side - pic.height) // 2)
                                )
                                return plate
                            if pic.getchannel("A").getextrema() == (255, 255):
                                pic.putalpha(_rounded(*sz, min(sz) // 4))
                            canvas = Image.new("RGBA", (side, side))
                            canvas.paste(pic, ((side - sz[0]) // 2, (side - sz[1]) // 2))
                            return canvas
        except (OSError, ValueError, OverflowError, SyntaxError, Image.DecompressionBombError):
            pass
    return _generated(_icon_key(entry_id, name, path), name, entry_id).resize(
        (side, side), RESAMPLE
    )


def _app_icon(canvas, entry, cx, cy, size):
    icon = _icon(entry.get("icon", ""), entry["id"], _clean(entry.get("name")), size)
    pos = (cx - size // 2, cy - size // 2)
    if canvas.mode == "RGBA":
        canvas.alpha_composite(icon, pos)
    else:
        canvas.paste(icon, pos, icon)


@lru_cache(maxsize=5)
def _glyph(name, color):
    im = Image.new("RGBA", (128, 128))
    d = ImageDraw.Draw(im)
    if name == "back":
        d.line(((78, 31), (45, 64), (78, 97)), fill=color, width=10, joint="curve")
    elif name == "next":
        d.line(((49, 31), (82, 64), (49, 97)), fill=color, width=10, joint="curve")
    else:
        _symbol(d, name, color)
    return im.resize((40, 40), RESAMPLE)


def _put(canvas, name, x, y, color=INK):
    img = _glyph(name, color)
    canvas.paste(img, (x - 20, y - 20), img)


def _name(app):
    app_id = str(app.get("id") or "").lower()
    for prefix, short in (
        ("map_vision", "看图问答"),
        ("map_voxcpm", "语音合成"),
        ("map_omni", "实时对话"),
        ("map_ocr", "文字识别"),
    ):
        if app_id == prefix or app_id.startswith(prefix + "_"):
            return short
    return _clean(app.get("name")) or _clean(app.get("id")) or "应用"


def _theme(now):
    return 0 if 5 <= now.hour < 8 else 1 if 8 <= now.hour < 17 else 2 if 17 <= now.hour < 19 else 3


def _greeting(now):
    if now.hour < 5:
        return "夜深了"
    if now.hour < 11:
        return "早上好"
    if now.hour < 14:
        return "中午好"
    if now.hour < 18:
        return "下午好"
    return "晚上好"


@lru_cache(maxsize=1)
def _strips(style):
    # Share the exact middle strip with the native animator. No second
    # full-size Pillow background is pinned between frames.
    raw = _paint_sky(style).tobytes()
    top = WIDTH * GRID_TOP * 3
    bottom = WIDTH * GRID_END * 3
    return raw[:top], raw[top:bottom], raw[bottom:]


def _panorama(style):
    # Each caller owns this canvas. It may paint over the background in place.
    return Image.frombytes("RGB", (WIDTH, HEIGHT), b"".join(_strips(style)))


def _grid_sky(style):
    return _strips(style)[1]


def resume_card(base):
    """Mark a parked session without showing conversation data or caching its frame."""
    im = base.copy()
    # Replace just the label on the movable layer, including its antialiased edges.
    if "icons" in base.info:
        layer = Image.frombytes("RGBA", GRID, base.info["icons"])
        y = 200 - GRID_TOP
        ImageDraw.Draw(layer).rounded_rectangle((25, y, 149, y + 40), 18, TEAL)
        _center(ImageDraw.Draw(layer), 87, y + 20, "继续对话", 19, PAPER, 114)
        im.info["icons"] = layer.tobytes()
        im.paste(Image.frombytes("RGB", GRID, base.info["wall"]), (0, GRID_TOP))
        im.paste(layer, (0, GRID_TOP), layer)
    else:
        _box(im, (25, 200, 150, 241), TEAL, 18)
        _center(ImageDraw.Draw(im), 87, 220, "继续对话", 19, PAPER, 114)
    return im


NOTICES = {
    "settings": "设置会改动系统参数，按 Func 返回桌面。",
    "app_store": "商店需要联网，安装或更新将改动系统应用。",
    "modelbest_update": "系统更新会联网检查版本，安装期间请勿断电。",
    "camera": "会开启相机，手动拍摄的内容保存在设备上。",
    "photos": "将读取设备上的照片和视频。",
    "map_omni_cam2": "自研对话使用个人 Key，通话时可能上传音视频。",
    "o5_harness": "官方 O5，通话时可能上传麦克风和摄像头画面。",
    "map_vision_cam2": "可能打开相机并向云端发送图像。",
    "map_voxcpm_cam2": "可能向云端发送文字并使用扬声器播放语音。",
    "map_ocr_cam2": "可能打开相机并向云端发送文档图像。",
    "scan_qrcode": "打开相机并读取二维码内容。",
    "benchmark": "启动测试后会持续使用计算资源。",
    "minicpm_go": "语音和看图功能可能使用麦克风、相机和网络。",
    "face_emotion": "使用相机分析画面中的表情。",
    "face_landmarks": "使用相机定位人脸特征点。",
    "face_recognizer": "使用相机识别人脸，可能读取或保存人脸资料。",
    "face_tracking": "使用相机跟踪人脸位置。",
    "gesture_classifier": "使用相机识别手势。",
    "hand_landmarks": "使用相机定位手部特征点。",
    "human_pose": "使用相机定位人体关节。",
    "human_pose_classifier": "使用相机识别人体姿态。",
    "mono_depth_estimation": "使用相机估算景物距离。",
    "ocr": "使用相机识别镜头内的文字。",
    "self_learn_classifier": "使用相机采集图像，可能保存分类样本。",
    "self_learn_tracker": "使用相机学习并跟踪指定目标。",
    "tracker_counter": "使用相机跟踪和统计目标。",
    "yolo11_seg": "使用相机分割画面中的目标。",
    "yolo_obb": "使用相机检测物体及其方向。",
    "desktop_monitor": "可能访问局域网并连接电脑端监控服务。",
    "http_file_browser": "将开启 HTTP 服务，其他设备可能访问板上文件。",
    "mouse": "可能向 USB 连接的电脑发送鼠标动作。",
    "thermal256_camera": "使用相机与热成像外设，需要匹配的硬件。",
    "thermal256_night_vision": "使用相机与热成像外设，需要匹配的硬件。",
    "rtsp_stream": "会打开摄像头、麦克风并在网络上提供直播。",
    "rtmp_live": "可能通过网络推送摄像头画面和麦克风声音。",
    "webrtc_stream": "会使用摄像头，可能通过网络共享画面。",
    "yoloworld": "可能打开摄像头和麦克风。",
    "imu_ahrs": "读取板载姿态传感器，按 Func 可退出。",
    "usb_hand_ctrl": "可能操作相机并向电脑发送 USB 输入。",
    "usb_pose_mario": "可能操作相机并向电脑发送 USB 输入。",
}


def _route(app):
    """Artwork cache version only. The display host verifies actual eligibility."""
    if app.get("managed"):
        return True
    try:
        from session import EXPERIMENTAL, verified

        if app["id"] in EXPERIMENTAL and verified(app["id"]):
            return "trial"
        from settings_surface import has_badge

        if has_badge(app["id"]):
            return "trial"
    except (ImportError, AttributeError, KeyError, OSError, RuntimeError, ValueError):
        pass
    return False


def _signature(path):
    try:
        data = os.stat(path)
        return (data.st_ino, data.st_size, data.st_mtime_ns)
    except (ValueError, OSError, TypeError):
        return None


def _sheet_key(items, page, pages):
    # Changes to order, icons, language, app version eligibility or rendering
    # code disable a stale sheet. Touch actions are never read from this file.
    rows = [
        (x["id"], x.get("name"), _route(x), x.get("icon"), _signature(x.get("icon"))) for x in items
    ]
    key = (
        hashlib.sha256(Path(__file__).read_bytes()).digest(),
        FONT,
        _signature(FONT),
        page,
        pages,
        rows,
    )
    return hashlib.sha256(repr(key).encode("utf8")).hexdigest()


def _unpack(file, cap, key):
    # Only pre-rendered public artwork. Limit decompression before allocating pixels.
    try:
        meta = file.lstat()
        if not stat.S_ISREG(meta.st_mode) or not 64 < meta.st_size < 1024 * 1024:
            return None
        blob = file.read_bytes()
        if blob[:64] != key.encode("ascii"):
            return None
        z = zlib.decompressobj()
        raw = z.decompress(blob[64:], cap + 1)
        if not z.eof or z.unused_data or len(raw) != cap:
            return None
        return raw
    except (OSError, zlib.error, ValueError):
        return None


def _packed(file, size, key):
    raw = _unpack(file, size[0] * size[1] * 3, key)
    return Image.frombytes("RGB", size, raw) if raw is not None else None


@lru_cache(maxsize=4)
def _link_tile(percent, charging, wifi):
    """Opaque 60 x 68 inset inside the header card, supersampled only on change."""
    # Draw at 3x so the smallest dots, bolt and battery digits retain their edges.
    pic = Image.new("RGB", (180, 204), PAPER)
    d = ImageDraw.Draw(pic)
    # One dot plus three arcs. A slash means disconnected. A muted fan with
    # a coloured dot is associated but has no reliable RSSI reading yet.
    muted = "#CAD7DE"
    for level, radius in ((4, 25), (3, 18), (2, 11)):
        r = radius * 3
        colour = INK if wifi >= level else muted
        d.arc((90 - r, 81 - r, 90 + r, 81 + r), 221, 319, fill=colour, width=12)
    dot = TEAL if wifi == -1 else INK if wifi > 0 else muted
    d.ellipse((81, 72, 99, 90), fill=dot)
    if wifi == 0:
        d.line((52, 6, 129, 84), fill=PAPER, width=20)
        d.line((52, 6, 129, 84), fill=MUTED, width=10)
    elif wifi == -2:
        d.ellipse((112, 38, 157, 83), fill=PAPER)
        _center(d, 135, 61, "?", 43, MUTED, strong=True)
    elif wifi == -3:
        d.ellipse((122, 40, 177, 95), fill="#B73B23", outline=PAPER, width=4)
        _center(d, 150, 68, "!", 43, PAPER, strong=True)

    # The number stays legible on both sides of the fill boundary.
    known = type(percent) is int and 0 <= percent <= 100
    text = str(percent) if known else "--"
    low = known and percent <= 20 and not charging
    ink = TEAL if charging else "#B82740" if low else INK
    tail = "#277968" if charging else "#AB4553" if low else "#566D79"
    mask = _rounded(156, 81, 24)
    pic.paste(tail, (6, 111, 162, 192), mask)
    d.rounded_rectangle((167, 136, 176, 166), radius=5, fill=ink)
    if known and percent > 0:
        width = round(156 * percent / 100.0)
        pic.paste(ink, (6, 111, 6 + width, 192), mask.crop((0, 0, width, 81)))
    if charging:
        d.polygon([(38, 123), (17, 155), (29, 155), (25, 179), (49, 145), (36, 145)], fill=PAPER)
    size = 54 if charging and len(text) == 3 else 63 if len(text) == 3 else 69
    font = _font(size)
    left, top, right, bottom = d.textbbox((0, 0), text, font=font)
    cx = 101 if charging else 84
    d.text(
        (cx - (left + right) // 2, 151 - (top + bottom) // 2),
        text,
        font=font,
        fill=PAPER,
        stroke_width=2,
        stroke_fill=PAPER,
    )
    return pic.resize((60, 68), RESAMPLE)


class Desktop:
    """Draw a desktop and map releases to app IDs. Caller handles swipes, launching and consent."""

    def __init__(self):
        self.pages = 1
        self.warm = True
        self.light = False
        self.page = 0
        self.settings = False
        self.theme = None
        self.clock = datetime.now
        self._hits = []
        self.sheets = None
        self.banner = None
        self.link_status = (None, False, -2)
        self.shade = None
        self.metrics = {}
        self.has_go = False

    def _hit(self, rect, action):
        self._hits.append((rect, action))

    def target_at(self, x, y):
        # A release check must never activate a setting or another tile.
        for (l, t, r, b), target in reversed(self._hits):
            if l <= x < r and t <= y < b:
                return target
        return None

    def tap(self, x, y):
        for (left, top, right, bottom), action in reversed(self._hits):
            if left <= x < right and top <= y < bottom:
                if action == ":settings":
                    self.settings = not self.settings
                    self._hits = []
                    return None
                if action.startswith(":theme:"):
                    theme = action.rsplit(":", 1)[1]
                    self.theme = None if theme == "auto" else int(theme)
                    return None
                if action == "@refresh" or (self.settings and action == "@jobs"):
                    self.settings = False
                    self._hits = []
                    if action == "@refresh":
                        _icon.cache_clear()
                return action
        return None

    def refresh_banner(self):
        now = self.clock()
        style = _theme(now) if self.theme is None else self.theme
        stamp = (style, now.date(), now.hour, now.minute, self.link_status)
        if not self.banner or self.banner[0] != stamp:
            if self.banner and self.banner[0][:4] == stamp[:4]:
                # Keep the previous banner immutable for in-flight transitions.
                header = self.banner[1].copy()
            else:
                header = Image.frombytes("RGB", (WIDTH, GRID_TOP), _strips(style)[0])
                self._header(header, now, style)
            header.paste(_link_tile(*self.link_status), (558, 25))
            self.banner = stamp, header
        return style

    def draw(self, apps, page=0):
        self._hits = []
        items = sorted(
            (a for a in apps if a.get("id") and not a["id"].startswith(("@", ":"))),
            key=lambda a: PRIORITY.get(a["id"], 2),
        )
        self.has_go = bool(items and items[0]["id"] == "minicpm_go")
        self.pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(self.pages - 1, max(0, int(page)))
        if self.settings:
            style = _theme(self.clock()) if self.theme is None else self.theme
            return self._preferences(items, style)
        style = self.refresh_banner()
        im = _panorama(style)
        im.info["clock"] = self.banner[0]
        if self.shade and self.shade[0] != self._shade_key(style, len(items), self.has_go):
            self.shade = None
        self._hit((547, 10, 630, 95), ":settings")
        first = self.page * PAGE_SIZE
        visible = items[first : first + PAGE_SIZE]
        loaded = bool(visible and self.sheets and self._load_sheet(im, visible, style))
        im.paste(self.banner[1], (0, 0))
        plane = None if loaded else Image.new("RGBA", (WIDTH, GRID_END))
        for i, app in enumerate(visible):
            self._tile(plane, app, i)
        if not items:
            d = ImageDraw.Draw(plane)
            _center(d, 320, 208, "还没有可用的应用", 25, PAPER)
            _center(d, 320, 250, "检查应用目录，或重新读取应用列表", 19, PAPER)
            rect = (177, 286, 463, 352)
            _box(plane, rect, TEAL)
            _center(d, 320, 318, "刷新应用", 22, PAPER)
            self._hit(rect, "@refresh")
        if not loaded:
            grid = plane.crop((0, GRID_TOP, WIDTH, GRID_END))
            im.paste(grid, (0, GRID_TOP), grid)
            im.info["icons"] = grid.tobytes()
            im.info["wall"] = _grid_sky(style)
        self._footer(None if loaded else im)
        return im

    def _load_sheet(self, im, visible, style):
        # The payload has no baked-in mountain pixels in the scrollable area.
        raw = _unpack(
            self.sheets / (str(self.page) + ".rgbz"),
            ICON_BYTES + DOCK[0] * DOCK[1] * 3,
            _sheet_key(visible, self.page, self.pages),
        )
        if raw is None:
            return False
        im.info["icons"] = raw[:ICON_BYTES]
        im.info["wall"] = _grid_sky(style)
        fg = Image.frombuffer("RGBA", GRID, im.info["icons"], "raw", "RGBA", 0, 1)
        im.paste(fg, (0, GRID_TOP), fg)
        im.paste(Image.frombytes("RGB", DOCK, raw[ICON_BYTES:]), (0, GRID_END))
        return True

    def _header(self, im, now, style):
        d = ImageDraw.Draw(im)
        ink = PAPER if style == 3 else INK
        _text(d, 22, 45, now.strftime("%H:%M"), 49, ink, 156, strong=True)
        day = "一二三四五六日"[now.weekday()]
        _text(d, 26, 89, f"{now.month}月{now.day}日  星期{day}", 18, ink, 207)
        _text(d, 179, 48, _greeting(now), 16, ink, 67)
        # The companion bubble ends at x=545. Align its top and bottom edges.
        shadow = _rounded(72, 84, 20).point(lambda alpha: alpha * 56 // 255)
        im.paste(INK, (552, 20, 624, 104), shadow)
        _box(im, (552, 17, 624, 101), PAPER, 20)
        # A visible top handle lives in the space between the time and mascot.
        d.line(((201, 13), (211, 18), (221, 13)), fill=ink, width=2, joint="curve")

    def _tile(self, im, app, i):
        x, y = 16 + i % 4 * 155, GRID_TOP + i // 4 * 137
        self._hit((x, y, x + 143, y + 125), app["id"])
        if im is None:
            return
        cx = x + 71
        if im.mode == "RGBA":
            shadow = Image.new("RGBA", (72, 72), "#103749")
            shadow.putalpha(_rounded(72, 72, 19))
            im.paste(shadow, (cx - 36, y + 13))
        else:
            _box(im, (cx - 36, y + 13, cx + 36, y + 85), "#103749", 19)
        _app_icon(im, app, cx, y + 46, 74)
        label = _name(app)
        size = next((n for n in (19, 17) if _font(n).getlength(label) <= 134), 16)
        d = ImageDraw.Draw(im)
        _center(d, cx, y + 105, label, size, "#0A293B", 134)
        _center(d, cx, y + 104, label, size, PAPER, 134)

    def _footer(self, im):
        for active, x, action in (
            (self.page > 0, 16, "@prev"),
            (self.page + 1 < self.pages, 544, "@next"),
        ):
            if active:
                self._hit((x, 399, x + 76, 461), action)
        if self.has_go:
            self._hit((100, 399, 254, 461), "@ai")
            self._hit((386, 399, 540, 461), "@jobs")
            self._hit((262, 399, 378, 461), "@recent")
        if im is None:
            return
        d = ImageDraw.Draw(im)
        _box(im, (18, 395, 622, 462), "#486772", 33)
        _box(im, (19, 396, 621, 461), "#203F51", 32)
        for active, x, icon in (
            (self.page > 0, 55, "back"),
            (self.page + 1 < self.pages, 585, "next"),
        ):
            _put(im, icon, x, 428, "#E8FFFF" if active else "#61818F")
        for x in (92, 548):
            d.line((x, 416, x, 440), fill="#426275", width=1)
        if self.has_go:
            _text(d, 157, 428, "AI 操作", 21, PAPER)
            _text(d, 439, 428, "后台任务", 20, PAPER)
            _put(im, "focus", 131, 429, "#7BF4CF")
            d.rounded_rectangle((405, 416, 429, 434), 5, outline="#9ACBFF", width=3)
            d.line([(407, 437), (411, 441), (425, 441), (429, 437)], fill="#9ACBFF", width=3)
        else:
            _center(d, 181, 428, "左右滑动翻页", 17, "#C1D1D8")
            _center(d, 460, 428, "顶部下拉设置", 17, "#C1D1D8")
        if self.has_go:
            _center(d, 320, 417, "最近", 16, "#D4E6EF")
        n = min(7, self.pages)
        start = max(0, min(self.pages - n, self.page - n // 2))
        x = 320 - (n * 13 + 5) // 2
        for i in range(start, start + n):
            w = 18 if self.page == i else 7
            y = 438 if self.has_go else 425
            _box(im, (x, y, x + w, y + 7), PAPER if self.page == i else "#6F8C9A", 3)
            x += w + 6
        _box(im, (263, 471, 377, 476), "#C1D1D8", 3)

    def _shade_key(self, style, count, has_go):
        return (
            style,
            self.theme,
            has_go,
            self.warm,
            self.light,
            getattr(self, "save_failed", False),
            count,
        )

    def warm_shade(self, apps):
        """Prime one control-center background without changing the current page or targets."""
        style = _theme(self.clock()) if self.theme is None else self.theme
        ids = [a["id"] for a in apps if a.get("id") and not a["id"].startswith(("@", ":"))]
        self._shade_template(self._shade_key(style, len(ids), "minicpm_go" in ids))
        for token in (*"0123456789.", " MiB", " GHz", " °C", " Hz"):
            _meter_piece(token)
        _meter_status("预热就绪 · 点此刷新")

    def _shade_template(self, key):
        # Preview uses a shallow Desktop copy. Share only immutable pixels and targets.
        if self.shade and self.shade[0] == key:
            return self.shade
        style, theme_id, has_go, warm, light, save_failed, count = key
        hits = []
        im = _gradient(WIDTH, HEIGHT, "#0E3143", "#115058", "#102A40", "#0E283A")
        d = ImageDraw.Draw(im)
        _box(im, (18, 20, 76, 76), "#24495B", 28)
        _put(im, "back", 47, 49, PAPER)
        hits.append(((6, 3, 92, 84), ":settings"))
        _text(d, 96, 46, "控制中心", 28, PAPER)
        _box(im, (236, 18, 351, 76), "#24495B", 26)
        _center(d, 294, 47, "最近使用", 18, "#DAF3FC", 106)
        hits.append(((236, 18, 351, 76), "@recent"))
        rect = (365, 18, 622, 76)
        _box(im, rect, "#B3F8DF" if warm else "#2C5365", 26)
        mode = ("轻量" if light else "全速") if warm else "关闭"
        _center(d, 493, 47, "快速启动  ·  " + mode, 20, INK if warm else PAPER, 234)
        hits.append((rect, "@warm"))
        _box(im, (18, 92, 622, 225), "#204556", 23)
        for i, label in enumerate(("可用内存", "CPU 频率", "芯片温度", "屏幕刷新")):
            x = 97 + i * 149
            _center(d, x, 117, label, 16, "#B7CDD5")
            if i < 3:
                d.line((x + 75, 116, x + 75, 153), fill="#406170", width=1)
        _text(d, 38, 199, f"{count} 个应用", 16, "#CDE0E5")
        _text(d, 23, 250, "桌面壁纸", 19, PAPER)
        _text(
            d,
            616,
            250,
            "保存失败，仅本次生效" if save_failed else "更改后自动保存",
            15,
            "#B7CDD5",
            190,
            "rm",
        )
        for i, (label, theme) in enumerate(
            (("自动", None), ("晨曦", 0), ("晴日", 1), ("落日", 2), ("星夜", 3))
        ):
            x = 18 + i * 123
            rect = (x, 272, x + 112, 350)
            on = theme == theme_id
            _box(im, rect, "#B3F8DF" if on else "#204556", 18)
            sky = SCENES[style if theme is None else theme]
            thumb = _gradient(96, 33, sky[0], sky[1], sky[2], sky[3])
            mini = ImageDraw.Draw(thumb)
            mini.ellipse((56, 6, 68, 18), fill=sky[3])
            mini.polygon(
                [(0, 7), (22, 20), (32, 16), (61, 26), (86, 12), (96, 17), (96, 33), (0, 33)],
                fill=sky[4],
            )
            mini.polygon(
                [(0, 16), (25, 24), (57, 29), (71, 21), (76, 22), (96, 10), (96, 33), (0, 33)],
                fill=sky[7],
            )
            im.paste(thumb, (x + 8, 280), _rounded(96, 33, 11))
            _center(d, x + 56, 330, label, 17, INK if on else PAPER)
            hits.append((rect, ":theme:" + ("auto" if theme is None else str(theme))))
        secondary = ("后台任务", "@jobs") if has_go else ("回到桌面", ":settings")
        for i, (label, action) in enumerate((("刷新应用", "@refresh"), secondary)):
            x = 18 + i * 309
            rect = (x, 368, x + 295, 432)
            _box(im, rect, "#224858" if i == 0 else "#275464", 22)
            _center(d, x + 148, 400, label, 21, PAPER)
            hits.append((rect, action))
        _center(d, 320, 452, "边缘内滑返回   ·   底部上滑回桌面", 16, "#B9CED8")
        _box(im, (263, 471, 377, 476), "#C1D1D8", 3)
        self.shade = key, im.tobytes(), tuple(hits)
        return self.shade

    def _preferences(self, items, style):
        _, pixels, hits = self._shade_template(self._shade_key(style, len(items), self.has_go))
        self._hits = list(hits)
        im = Image.frombytes("RGB", (WIDTH, HEIGHT), pixels)
        d = ImageDraw.Draw(im)
        m = self.metrics

        def number(key, unit):
            value = m.get(key)
            return f"{value:.1f} {unit}" if value is not None else "—"

        available, total = m.get("available"), m.get("total")
        values = (
            f"{available} MiB" if available is not None else "—",
            number("ghz", "GHz"),
            number("celsius", "°C"),
            number("hz", "Hz"),
        )
        for i, value in enumerate(values):
            x = 97 + i * 149
            warn = (i == 2 and (m.get("celsius") or 0) >= 72) or (
                i == 0 and available is not None and available < 124
            )
            _text(d, x, 148, value, 21, "#FFBC7A" if warn else PAPER, 137, "mm", True, meter=im)
        if total and available is not None:
            _box(im, (39, 171, 601, 176), "#3D5D6D", 2)
            _box(
                im,
                (39, 171, 39 + max(6, min(562, round(562 * available / total))), 176),
                "#74E5C2" if available >= 124 else "#FFBC7A",
                2,
            )
        _text(d, 601, 199, m.get("state", "点此更新读数"), 16, "#8EF1D3", 396, "rm", meter=im)
        return im

    def transition(self, entry, kind="loading", detail=""):
        """A non-interactive loading or return frame, or a dismissible error."""
        self._hits = []
        entry = dict(entry or {})
        entry.setdefault("id", "")
        if kind == "loading" and not detail and not entry.get("managed"):
            detail = entry.get("notice") or NOTICES.get(entry["id"], "")
        style = _theme(self.clock()) if self.theme is None else self.theme
        im = _panorama(style)
        if kind == "loading" and self.sheets and not detail and entry.get("managed"):
            try:
                key = _sheet_key([entry], 0, 1)
                strip = (
                    _packed(self.sheets / ("open-" + entry["id"] + ".rgbz"), (540, 198), key)
                    if entry["id"].isidentifier()
                    else None
                )
                if strip:
                    _box(im, (20, 69, 620, 348), PAPER, 27, True)
                    im.paste(strip, (50, 84))
                    for i, col in enumerate((TEAL, "#68B7AC", "#BDDCD6")):
                        _box(im, (293 + 20 * i, 403, 306 + 20 * i, 416), col, 6)
                    return im
                file = self.sheets / ("open-" + key + ".png")
                if file.lstat().st_size < 512 * 1024 and not file.is_symlink():
                    with Image.open(file, formats=["PNG"]) as strip:
                        if strip.size == (540, 198) and strip.mode == "RGB":
                            _box(im, (20, 69, 620, 348), PAPER, 27, True)
                            im.paste(strip, (50, 84))
                            for i, col in enumerate((TEAL, "#68B7AC", "#BDDCD6")):
                                _box(im, (293 + 20 * i, 403, 306 + 20 * i, 416), col, 6)
                            return im
            except (OSError, ValueError, OverflowError, SyntaxError, Image.DecompressionBombError):
                pass
        d = ImageDraw.Draw(im)
        _box(im, (20, 69, 620, 348), PAPER, 27, True)
        _app_icon(im, entry, 320, 126, 76)
        if kind == "error":
            _center(d, 320, 197, "切换未完成", 26, INK)
            _wrap(d, detail or "暂时无法打开此应用，请返回后再试。", 240, 520, 3, 19)
            _box(im, (20, 370, 620, 458), PAPER, 23)
            _center(d, 320, 414, "点按屏幕返回桌面", 22, TEAL)
        else:
            label = (
                "正在返回松果桌面"
                if kind == "returning"
                else ("兼容打开 " if entry.get("compat") else "正在打开 ") + _name(entry)
            )
            _center(d, 320, 207, label, 26, INK, 542)
            default = (
                "正在恢复显示与触控"
                if kind == "returning"
                else "底部上滑回桌面"
                if entry.get("managed")
                else "按 Func 返回桌面"
            )
            if entry["id"] == "minicpm_go" and entry.get("managed") and kind == "loading":
                default = "长按右上角主页键可挂起对话"
            _wrap(d, detail or default, 252, 515, 3, 19)
            for i, col in enumerate((TEAL, "#68B7AC", "#BDDCD6")):
                _box(im, (293 + 20 * i, 403, 306 + 20 * i, 416), col, 6)
        return im
