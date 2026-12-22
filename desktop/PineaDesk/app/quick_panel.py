"""PineaDesk quick settings artwork. No input, media, service or preference access.

All coordinates are half-open 640 x 480. A foreground source is a public app
title, never a live app image, route, filename or conversation. The host owns
the hit list and the lifetime of the panel; this module does not modify ui.
"""

from functools import lru_cache
from types import SimpleNamespace
import math

from PIL import Image, ImageDraw
from desktop_ui import (
    HEIGHT,
    WIDTH,
    RESAMPLE,
    INK,
    PAPER,
    _box,
    _center,
    _clean,
    _gradient,
    _rounded,
    _text,
    _font,
    _fit,
)

_MINT = "#9AF0D3"
_SUN = "#FFDA89"
_DIM = "#B6CFD9"
_TILE = "#214354"
_HOT = "#FFC08A"
_WHITE = "#F6FBFF"
_TOP, _SOUND, _STATS, _SCENES, _FOOT = 68, 147, 228, 314, 400
RAIL_LEFT, RAIL_RIGHT = 169, 504
_CONTROLS = (
    ((143, 68, 531, 137), "@brightness"),
    ((143, 147, 531, 216), "@volume"),
    ((22, 147, 86, 216), "@mute"),
    ((18, 228, 622, 302), "@metrics"),
)


@lru_cache(maxsize=17)
def _glyph(symbol, color, size):
    """A few small antialiased strokes; no icon fonts or files on the drag path."""
    m = Image.new("L", (96, 96))
    d = ImageDraw.Draw(m)

    def stroke(*path, w=8):
        d.line(path, 255, w, joint="curve")
        for x, y in path:
            r = w // 2
            d.ellipse((x - r, y - r, x + r, y + r), 255)

    if symbol == "sun":
        d.ellipse((27, 27, 69, 69), fill=255)
        for i in range(8):
            dx, dy = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
            stroke(
                (48 + round(32 * dx), 48 + round(32 * dy)),
                (48 + round(42 * dx), 48 + round(42 * dy)),
                w=7,
            )
    elif symbol == "bolt":
        d.polygon([(56, 6), (17, 56), (43, 56), (37, 90), (80, 39), (52, 39)], 255)
    elif symbol in ("speaker", "silent"):
        d.polygon([(7, 35), (23, 35), (48, 15), (48, 81), (23, 61), (7, 61)], 255)
        if symbol == "silent":
            stroke((64, 36), (88, 60))
            stroke((64, 60), (88, 36))
        else:
            for r in (25, 40):
                d.arc((48 - r, 48 - r, 48 + r, 48 + r), -46, 46, fill=255, width=8)
    elif symbol == "clock":
        d.arc((10, 10, 86, 86), -165, 150, fill=255, width=8)
        stroke((11, 20), (11, 40), (31, 40))
        stroke((48, 26), (48, 48), (64, 58))
    elif symbol == "refresh":
        d.arc((11, 11, 85, 85), -10, 291, 255, 8)
        stroke((57, 4), (72, 20), (50, 26))
    elif symbol == "check":
        stroke((15, 49), (38, 72), (81, 23), w=12)
    elif symbol == "jobs":
        for y in (17, 48, 79):
            d.ellipse((8, y - 5, 18, y + 5), 255)
            stroke((34, y), (84, y))
    elif symbol == "apps":
        for x in (11, 54):
            for y in (11, 54):
                d.rounded_rectangle((x, y, x + 31, y + 31), 8, outline=255, width=7)
    elif symbol == "down":
        stroke((18, 35), (48, 64), (78, 35), w=10)
    elif symbol == "up":
        stroke((18, 61), (48, 32), (78, 61), w=9)
    else:
        raise ValueError(symbol)
    # Cache only the small final icon, never its 96 px drawing surface.
    img = Image.new("RGBA", (size, size), color)
    img.putalpha(m.resize(img.size, RESAMPLE))
    return img


def _icon(im, symbol, cx, cy, size=24, color=PAPER):
    p = _glyph(symbol, color, size)
    im.paste(p, (cx - size // 2, cy - size // 2), p)


def _group(im, cx, cy, symbol, title, color, width, size=19):
    f = _font(size)
    title = _fit(title, width - 30, f)
    x = round(cx - (30 + f.getlength(title)) * 0.5)
    _icon(im, symbol, x + 11, cy, 22, color)
    ImageDraw.Draw(im).text((x + 30, cy), title, font=f, anchor="lm", fill=color)


class _Strip:
    """Only completed control artwork enters this single-threaded LRU.

    Each builder yields between draw calls. A foreground request can finish
    atomically even if a cancelled idle generator was midway through a strip.
    """

    def __init__(self, build, limit):
        self.build, self.limit = build, limit
        self.rows = {}

    def cache_info(self):
        return SimpleNamespace(currsize=len(self.rows), maxsize=self.limit)

    def cache_clear(self):
        self.rows.clear()

    def steps(self, *key):
        if key not in self.rows:
            value = yield from self.build(*key)
            if key not in self.rows:
                if len(self.rows) >= self.limit:
                    self.rows.pop(next(iter(self.rows)))
                self.rows[key] = value

    def __call__(self, *key):
        if key not in self.rows:
            for _ in self.steps(*key):
                pass
        value = self.rows.pop(key)
        self.rows[key] = value
        return value


def _strip(limit):
    return lambda build: _Strip(build, limit)


def _background(y, bottom):
    """Continuous tint at strip boundaries, no full-screen scratch canvas."""

    def shade(x, v):
        p = (0.515 * x + 0.857 * v) / (0.515 * WIDTH + 0.857 * HEIGHT)
        a, b, t = (
            ((20, 58, 71), (16, 44, 60), p / 0.4)
            if p < 0.4
            else ((16, 44, 60), (12, 33, 48), min(1.0, (p - 0.4) / 0.55))
        )
        return tuple(round(l + t * (r - l)) for l, r in zip(a, b))

    return _gradient(
        WIDTH, bottom - y, shade(0, y), shade(WIDTH, y), shade(0, bottom), shade(WIDTH, bottom)
    )


def _number(metrics, key):
    try:
        v = float(metrics[key])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    return v if math.isfinite(v) and -100 <= v <= 99999 else None


def _link(metrics):
    try:
        capacity, charging, signal = metrics["link_status"]
    except (ValueError, KeyError, TypeError):
        return None, False, -2
    if type(capacity) is not int or not 0 <= capacity <= 100:
        capacity = None
    if type(signal) is not int or not -3 <= signal <= 4:
        signal = -2
    return capacity, charging is True and capacity is not None, signal


@lru_cache(maxsize=4)
def _status(link):
    """High-contrast icons for the dark panel, using the desktop level semantics."""
    percent, charging, wifi = link
    im = Image.new("RGBA", (264, 96))
    d = ImageDraw.Draw(im)
    off = "#57788A"
    for level, r in ((4, 48), (3, 33), (2, 18)):
        d.arc(
            (45 - r, 68 - r, 45 + r, 68 + r),
            225,
            315,
            fill=_WHITE if wifi >= level else off,
            width=8,
        )
    d.ellipse((40, 60, 50, 70), fill=_MINT if wifi == -1 else _WHITE if wifi > 0 else off)
    if wifi == 0:
        d.line((16, 15, 72, 71), fill="#112C3C", width=14)
        d.line((16, 15, 72, 71), fill=_DIM, width=7)
    elif wifi == -2:
        _center(d, 71, 56, "?", 34, _DIM, strong=True)
    elif wifi == -3:
        d.ellipse((54, 37, 92, 75), fill="#FFD187")
        _center(d, 73, 56, "!", 32, INK, strong=True)
    low = percent is not None and percent <= 20 and not charging
    color = _MINT if charging else "#FFADB2" if low else "#ECF7FC"
    d.rounded_rectangle((96, 15, 221, 80), 20, fill=color)
    d.rounded_rectangle((225, 35, 233, 61), 4, fill=color)
    if charging:
        d.polygon([(120, 26), (104, 51), (114, 51), (111, 70), (131, 42), (121, 42)], INK)
    digits = str(percent) if percent is not None else "--"
    font = _font(42 if charging and percent == 100 else 49)
    x = 175 if charging else 159
    l, t, r, b = d.textbbox((0, 0), digits, font=font)
    d.text((x - (l + r) // 2, 48 - (t + b) // 2), digits, font=font, fill=INK, stroke_width=2)
    return im.resize((88, 32), RESAMPLE)


@_strip(2)
def _head(source, clock, link):
    im = _background(0, _TOP)
    d = ImageDraw.Draw(im)
    _text(d, 22, 34, "控制中心", 26, _WHITE, strong=True)
    yield
    _box(im, (145, 31, 152, 38), _MINT, 3)
    _text(d, 161, 34, source or "桌面", 16, "#C3DCE4", 276)
    yield
    _text(d, 518, 34, clock or "--:--", 21, _WHITE, 76, "rm", True)
    tile = _status(link or (None, False, -2))
    im.paste(tile, (539, 18), tile)
    return im.tobytes(), ()


@lru_cache(maxsize=38)
def _piece(token, size, strong):
    """Only a fixed alphabet of digits, units and two short state labels."""
    f = _font(size)
    width = round(f.getlength(token))
    mask = Image.new("L", (width + 6, 36))
    d = ImageDraw.Draw(mask)
    d.text((3, 18), token, font=f, anchor="lm", fill=255, stroke_width=int(strong))
    return width, mask


def _stamps(im, x, y, parts, ink, center=False):
    width = sum(w for w, _ in parts)
    left = x - (width // 2 if center else width)
    for advance, mask in parts:
        im.paste(ink, (left - 3, y - 18, left - 3 + mask.width, y + 18), mask)
        left += advance


@_strip(1)
def _readings_base():
    im = _background(_STATS, _SCENES)
    _box(im, (18, 0, 622, 74), "#1A394A", 20)
    _box(im, (567, 14, 613, 60), "#264B5B", 23)
    _icon(im, "refresh", 590, 37, 22, _MINT)
    yield
    d = ImageDraw.Draw(im)
    for i, title in enumerate(("可用内存", "CPU 频率", "芯片温度", "屏幕刷新")):
        x = 87 + i * 137
        _center(d, x, 22, title, 15, _DIM)
        if i < 3:
            d.line((x + 68, 17, x + 68, 56), fill="#325263")
        yield
    return im


def _values(metrics):
    # The warning uses the unrounded reading. 71.99 and 72.01 display as
    # 72.0 but must not share the same colour.
    rows = []
    for i, key in enumerate(("available", "ghz", "celsius", "hz")):
        v = _number(metrics, key)
        warn = v is not None and ((i == 0 and v < 124) or (i == 2 and v >= 72))
        value = None if v is None else (str(int(v)) if not i else f"{v:.1f}")
        rows.append((value, warn))
    return tuple(rows)


@_strip(2)
def _readings(values):
    im = _readings_base().copy()
    for i, (value, warn) in enumerate(values):
        parts = [_piece(c, 20, True) for c in value or "—"]
        if value:
            parts.append(_piece((" MiB", " GHz", " °C", " Hz")[i], 15, False))
        _stamps(im, 87 + i * 137, 50, parts, _HOT if warn else _WHITE, center=True)
        yield
    return im.tobytes()


_PALETTES = (
    ("#B4E7F2", "#FFE9AF", "#FFF8CE", "#68B4BF", "#357D82", "#164753"),
    ("#FFB7A6", "#FFEDBC", "#FFFAE1", "#C98891", "#895E77", "#3A3B5A"),
    ("#82D6FB", "#CBF9E7", "#FFF3B4", "#48ABBC", "#267F91", "#103F59"),
    ("#FF896B", "#FFD297", "#FFDF85", "#CC6262", "#944259", "#532C49"),
    ("#142644", "#4768A3", "#FFEDAC", "#34557A", "#213E66", "#0E233E"),
)


@lru_cache(maxsize=5)
def _scene(i):
    sky, low, sun, far, mid, front = _PALETTES[i]
    im = _gradient(228, 148, sky, sky, low, low)
    d = ImageDraw.Draw(im)
    d.ellipse((138, 20, 182, 64), fill=sun)
    if i == 4:
        d.ellipse((148, 12, 192, 56), fill="#263E65")
        for x, y in ((20, 12), (48, 8), (100, 15), (60, 24), (32, 18)):
            d.ellipse((2 * x - 1, 2 * y - 1, 2 * x + 1, 2 * y + 1), fill=PAPER)
    d.polygon(
        [
            (0, 46),
            (30, 64),
            (80, 24),
            (120, 58),
            (130, 52),
            (168, 70),
            (222, 36),
            (228, 40),
            (228, 148),
            (0, 148),
        ],
        fill=far,
    )
    d.polygon([(62, 38), (80, 24), (104, 44), (84, 36), (80, 40), (74, 34)], fill=PAPER)
    d.polygon(
        [
            (0, 64),
            (24, 74),
            (50, 54),
            (118, 80),
            (160, 56),
            (198, 64),
            (228, 50),
            (228, 148),
            (0, 148),
        ],
        fill=mid,
    )
    d.polygon(
        [
            (0, 70),
            (32, 72),
            (72, 80),
            (96, 90),
            (128, 94),
            (151, 93),
            (194, 81),
            (228, 66),
            (228, 148),
            (0, 148),
        ],
        fill=front,
    )
    for x, y, t in ((22, 54, 80), (38, 44, 82), (194, 64, 86), (210, 44, 84)):
        d.polygon([(x - 9, t), (x, y), (x + 9, t)], fill=front)
    return im.resize((112, 74), RESAMPLE)


@_strip(1)
def _themes(selected):
    im = _background(_SCENES, _FOOT)
    d = ImageDraw.Draw(im)
    hits = []
    for i, (title, theme) in enumerate(
        (("自动", None), ("晨曦", 0), ("晴日", 1), ("落日", 2), ("星夜", 3))
    ):
        x = 18 + i * 123
        active = selected == theme
        pic = _scene(i)
        if active:
            _box(im, (x, 0, x + 112, 74), _MINT, 17)
            im.paste(pic.crop((3, 3, 109, 71)), (x + 3, 3), _rounded(106, 68, 14))
            _box(im, (x + 28, 46, x + 47, 65), _MINT, 9)
            _icon(im, "check", x + 37, 55, 17, INK)
        else:
            im.paste(pic, (x, 0), _rounded(112, 74, 17))
        _center(d, x + (68 if active else 56), 56, title, 16, PAPER)
        hits.append(
            (
                (x, _SCENES, x + 112, _SCENES + 74),
                ":theme:" + ("auto" if theme is None else str(theme)),
            )
        )
        yield
    return im.tobytes(), tuple(hits)


@_strip(2)
def _foot(source, has_go, warm, light, paused, failed):
    im = _background(_FOOT, HEIGHT)
    d = ImageDraw.Draw(im)
    hits = [((18, 400, 164, 454), "@warm")]
    _box(im, (18, 0, 164, 54), _MINT if warm else _TILE, 19)
    ink = INK if warm else PAPER
    _icon(im, "clock" if paused else "bolt", 40, 27, 22, ink)
    _text(d, 60, 27, ("轻量启动" if light else "全速启动") if warm else "关闭预热", 16, ink, 72)
    _icon(im, "down", 143, 27, 17, ink)
    yield
    if source is None:
        entries = [
            (173, 316, "最近使用", "@recent", "clock"),
            (326, 470 if has_go else 622, "刷新应用", "@refresh", "apps"),
        ]
        if has_go:
            entries.append((479, 622, "后台任务", "@jobs", "jobs"))
        for x, r, title, action, icon in entries:
            _box(im, (x, 0, r, 54), "#214456", 19)
            _group(im, (x + r) // 2, 27, icon, title, "#E2F5FC", r - x - 8, 17)
            hits.append(((x, 400, r, 454), action))
            yield
    else:
        _group(im, 398, 27, "up", "上滑收起，继续使用 " + source, _DIM, 430, 17)
        yield
    if failed:
        _text(d, 22, 67, "保存失败，仅本次生效", 15, _HOT, 230)
    _box(im, (263, 65, 377, 70), "#D5E7EB", 3)
    return im.tobytes(), tuple(hits)


def _level(metrics, key):
    v = _number(metrics, key)
    lo = 10 if key == "brightness" else 0
    return None if v is None or v < lo or v > 100 else round(v)


def _badge(im, is_light, muted=False):
    bg = ("#4A4C43" if is_light else "#205658") if not muted else "#395569"
    fg = PAPER if muted else _SUN if is_light else _MINT
    _box(im, (28, 9, 80, 61), bg, 26)
    _icon(im, "sun" if is_light else "silent" if muted else "speaker", 54, 35, 29, fg)


@_strip(2)
def _row_base(is_light):
    im = _background(_TOP, _SOUND) if is_light else _background(_SOUND, _STATS)
    _box(im, (18, 0, 622, 69), _TILE, 23)
    yield
    _badge(im, is_light)
    _text(ImageDraw.Draw(im), 92, 35, "亮度" if is_light else "音量", 20, _WHITE)
    yield
    return im


@lru_cache(maxsize=2)
def _caps(radius):
    mask = _rounded(radius * 2, radius * 2, radius)
    return mask.crop((0, 0, radius, 2 * radius)), mask.crop((radius, 0, radius * 2, radius * 2))


def _slider(is_light, value, drag):
    """One row only. Reuse the rounded ends, legends and digit masks while dragging."""
    im = _row_base(is_light).copy()
    muted = not is_light and value == 0
    if muted:
        _badge(im, False, True)
    radius = 20 if drag else 17
    first, last = RAIL_LEFT, RAIL_RIGHT
    t, b = 35 - radius, 35 + radius
    _box(im, (first - radius, t, last + radius, b), "#375B6C", radius)
    if value is None:
        _stamps(im, 602, 35, [_piece("不可用", 17, False)], _DIM)
        return im.tobytes()
    minimum = 10 if is_light else 0
    x = first + round((last - first) * (value - minimum) / (100 - minimum))
    color = _SUN if is_light else "#C9D8E0" if muted else _MINT
    start, end = _caps(radius)
    im.paste(color, (first - radius, t, first, b), start)
    if x > first:
        im.paste(color, (first, t, x, b))
    im.paste(color, (x, t, x + radius, b), end)
    tip = 11 if drag else 8
    _box(im, (x - 2, 35 - tip, x + 2, 36 + tip), "#132F3B", 2)
    if muted:
        pieces = [_piece("静音", 19, False)]
    else:
        pieces = [_piece(c, 24, True) for c in str(value)]
        pieces.append(_piece("%", 16, False))
    _stamps(im, 602, 35, pieces, color if drag else _WHITE)
    return im.tobytes()


# Independent one-entry caches avoid evicting the unmodified slider on each move.
@lru_cache(maxsize=1)
def _brightness(value, drag):
    return _slider(True, value, drag)


@lru_cache(maxsize=1)
def _volume(value, drag):
    return _slider(False, value, drag)


def plan(ui, apps, source, metrics):
    """Only what changes the artwork or hit list. No pixels or references to ui."""
    title = None if source is None else _clean(source)[:64] or "当前应用"
    has_go = title is None and any(x.get("id") == "minicpm_go" for x in apps)
    status = _clean(metrics.get("state")).partition("·")[0].strip()
    now = ui.clock()
    drag = metrics.get("drag")
    bright = _level(metrics, "brightness")
    volume = _level(metrics, "volume")
    return (
        (title, f"{now.hour:02d}:{now.minute:02d}", _link(metrics)),
        (bright, bright is not None and drag in ("brightness", "@brightness")),
        (volume, volume is not None and drag in ("volume", "@volume")),
        (_values(metrics),),
        (ui.theme,),
        (
            title,
            has_go,
            ui.warm,
            ui.light,
            status == "会话已挂起",
            getattr(ui, "save_failed", False),
        ),
    )


def _compose(head, bright, audio, readings, themes, foot):
    return (
        b"".join((head[0], bright, audio, readings, themes[0], foot[0])),
        [*_CONTROLS, *themes[1], *foot[1]],
    )


def render_plan(parts):
    return _compose(
        _head(*parts[0]),
        _brightness(*parts[1]),
        _volume(*parts[2]),
        _readings(*parts[3]),
        _themes(*parts[4]),
        _foot(*parts[5]),
    )


def render_rgb(ui, apps, source=None, metrics=None):
    """Immutable RGB888 bytes and a fresh, independent hit list."""
    return render_plan(
        plan(ui, apps, source, getattr(ui, "metrics", {}) if metrics is None else metrics)
    )


def render(ui, apps, source=None, metrics=None):
    """Pillow host API. The panel never reads from or writes into an app buffer."""
    pixels, hits = render_rgb(ui, apps, source, metrics)
    return Image.frombytes("RGB", (WIDTH, HEIGHT), pixels), hits


def warm(ui, apps, source=None):
    """Prepare artwork for a later pull. Readings are placeholders until refreshed."""
    steps = idle_steps(ui, apps, source)
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value


def idle_steps(ui, apps, source=None, *, assemble=True):
    """Yield between cold draw calls. Never publish partially prepared strips."""
    parts = plan(ui, apps, source, {})
    yield from _head.steps(*parts[0])
    if assemble:
        head = _head(*parts[0])
    yield from _foot.steps(*parts[5])
    if assemble:
        foot = _foot(*parts[5])
    yield from _themes.steps(*parts[4])
    if assemble:
        themes = _themes(*parts[4])
    yield from _readings_base.steps()
    for bright in (True, False):
        yield from _row_base.steps(bright)
    for radius in (17, 20):
        _caps(radius)
        _rounded(RAIL_RIGHT - RAIL_LEFT + 2 * radius, radius * 2, radius)
        yield
    _glyph("silent", PAPER, 29)
    yield
    for c in "0123456789.—-":
        _piece(c, 20, True)
        yield
    for c in "0123456789":
        _piece(c, 24, True)
        yield
    for c in (" MiB", " GHz", " °C", " Hz"):
        _piece(c, 15, False)
        yield
    _piece("%", 16, False)
    yield
    _piece("静音", 19, False)
    yield
    _piece("不可用", 17, False)
    if not assemble:
        return
    yield from _readings.steps(*parts[3])
    return _compose(
        head, _brightness(*parts[1]), _volume(*parts[2]), _readings(*parts[3]), themes, foot
    )
