"""Desktop-only companion. No sensors, model access or app imports."""

from functools import lru_cache
import sys
from PIL import Image, ImageDraw
from buddy_cat import NAMES as _NAMES, POSES as _POSES, CAT, companion
from buddy_io import LIMIT

from desktop_ui import (
    _box,
    _center,
    _clean,
    _fit,
    _font,
    _text,
    _rounded,
    INK,
    MUTED,
    TEAL,
    SOFT,
    BLUE,
    CLOUD,
    PAPER,
    PAGE,
    AMBER,
)

# Keep clear of clock, gear and app tiles. All coordinates are half-open.
_HOME = (((240, 6, 330, 118), "hello"), ((330, 6, 545, 118), "open"))
_PET_XY, _BUBBLE_XY = (240, 6), (325, 17)
_BODY_SIZE, _BODY_WIDTH = 16, 160
_CHOICES = (
    ((23, 365, 213, 453), "local"),
    ((225, 365, 415, 453), "cloud"),
    ((427, 365, 617, 453), "off"),
)
_MODES = {
    "local": ("本地识别", "开镜头 · 仅本机", TEAL, SOFT),
    "cloud": ("云端陪伴", "开镜头 · 可能用积分", BLUE, CLOUD),
    "off": ("离线互动", "关镜头 · 不上云", "#694B97", "#EFE8FC"),
}
_PICKER = tuple(((167 + i * 59, 12, 221 + i * 59, 71), "skin" + str(i)) for i in range(len(_NAMES)))
_ACTIONS = tuple(
    ((23 + 150 * i, 295, 167 + 150 * i, 352), key)
    for i, key in enumerate(("memory", "scene", "say", "talk"))
)
_PANEL = (((528, 12, 625, 78), "close"),) + _CHOICES + _PICKER + _ACTIONS
_COATS = (
    ("#FFCD77", "#EF9242", "#AE522D", "#007465"),
    ("#FFFCF4", "#E4DFEE", "#9A8FB4", "#C9356E"),
    ("#CBF6CF", "#79D5AC", "#449174", "#8550B1"),
)
_STATES = {
    "off": ("镜头已关", _MODES["off"][0]),
    "starting": ("镜头启动中", "镜头正在启动"),
    "on": ("镜头开", "整只手对准镜头"),
    "busy": ("镜头忙", "镜头空闲后自动恢复"),
    "warm": ("板温较高", "降温后自动恢复识别"),
    "low": ("内存偏低", "内存充足后自动恢复"),
    "error": ("镜头异常", "正在重试镜头"),
}
_HANDS = {
    "wave": "挥手",
    "palm": "摊掌",
    "thumb": "点赞",
    "victory": "比耶",
    "point": "伸食指",
    "ok": "OK",
    "fist": "握拳",
}
_GUIDE = {
    "": ("还没看到手", "让手腕和指尖都入镜", "试试张开手掌，停一小会儿"),
    "partial": ("手没拍全", "往后退一点", "让手腕和指尖都在画面里"),
    "hand": ("手已入镜", "稳住一小会儿", "张开手掌，或用两根手指比耶"),
}
_PREVIEW_XY = (35, 91)
_SIZE = (192, 144)
_panel29 = (
    getattr(__import__("_pinealoop27"), "panel29", None)
    if "_pinealoop27" in sys.builtin_module_names
    else None
)
_panel35 = (
    getattr(__import__("_pinealoop27"), "panel35", None)
    if "_pinealoop27" in sys.builtin_module_names
    else None
)
_panel36 = (
    getattr(__import__("_pinealoop27"), "panel36", None)
    if "_pinealoop27" in sys.builtin_module_names
    else None
)
_panel44 = (
    getattr(__import__("_pinealoop27"), "panel44", None)
    if "_pinealoop27" in sys.builtin_module_names
    else None
)
_PARTNER_XY, _PARTNER_SIZE = (237, 91), (140, 144)
_MIC_XY, _MIC_SIZE = (392, 132), (210, 102)
_CALL_SECONDS = 300


def hit(x, y, opened):
    """The host swallows all other contacts on the modal sheet."""
    for (left, top, right, bottom), action in _PANEL if opened else _HOME:
        if left <= x < right and top <= y < bottom:
            return action
    return None


@lru_cache(maxsize=12)
def _pet(skin, pose, frame, panel=False):
    """Only generated pixels enter the cache. Cat art is shared with MiniCPM Go."""
    if skin >= CAT:
        return companion(skin, pose, frame, size=(76, 88) if panel else (95, 110))
    light, coat, shade, scarf = _COATS[skin]
    ink, cream, blush = "#352A38", "#FFF4D9", "#F48783"
    out = Image.new("RGBA", (38, 44))
    d = ImageDraw.Draw(out)
    joy, sleep = (
        pose in ("joy", "dance", "heart", "play", "wake", "done"),
        pose in ("rest", "nap", "sleep"),
    )
    beat = (0, 1, 3, 4, 4, 3, 1, 0)[frame]
    lift = (0, 1, 4, 5, 4, 2, 0, 0)[frame] if joy or pose == "surprise" else 0
    sway = (0, 1, 2, 1, 0, -1, -2, -1)[frame]
    y = 25 - lift + (1 if sleep or frame in (2, 3) else 0)
    if pose == "stretch":
        y -= beat
    if pose == "nod":
        y += (0, 1, 2, 0, 0, 1, 2, 0)[frame]
    if pose == "shy":
        y += beat // 2
    if pose == "eat":
        y += beat // 2
    if sleep:
        y += 2
    if pose == "talk":
        y -= beat // 3
    if pose == "angry":
        y += frame % 2
    d.ellipse((4, 38, 34, 42), fill=(10, 38, 60, 93))
    # Tail and silhouette distinguish the three Go skins, even in the dark.
    if skin == 0:
        t = 14 + sway - lift
        d.rounded_rectangle((1, t, 15, 36 - lift), 6, coat, ink)
        d.rounded_rectangle((3, t + 1, 13, t + 11), 4, light)
        d.rounded_rectangle((5, t + 5, 14, t + 13), 4, coat)
        d.arc((6, t + 6, 14, t + 13), 110, 330, shade)
        d.line((3, t + 7, 4, t + 5), cream)
    elif skin == 1:
        d.ellipse((5, y + 2, 14, y + 12), light, ink)
    else:
        pts = [(14, y + 10), (7, y + 10), (4, y + 7), (4, y + sway)]
        for width, fill in ((7, ink), (5, coat)):
            d.line(pts, fill, width, joint="curve")
        d.rounded_rectangle((1, y + sway - 5, 7, y + sway + 1), 2, light, ink)
    d.rounded_rectangle((12, y, 30, 37 - lift), 6, coat, ink)
    d.ellipse((15, y + 2, 27, y + 11), cream)
    for sign in (-1, 1):
        x = 21 + sign * 7
        d.rounded_rectangle((x - 3, 34 - lift, x + 2, 38 - lift), 2, light, ink)
    face = Image.new("RGBA", out.size)
    d = ImageDraw.Draw(face)
    for sign in (-1, 1):
        x = 21 + sign * 7
        if skin == 1:
            tip = max(0, y - 21 - (sway if sign == 1 else 0))
            d.rounded_rectangle((x - 3, tip, x + 3, y - 7), 3, light, ink)
            d.line((x, tip + 2, x, y - 9), blush, 2)
        else:
            d.polygon([(x - 4, y - 8), (x + 3 * sign, y - 15), (x + 4, y - 7)], coat, ink)
            d.polygon([(x - 1, y - 8), (x + 2 * sign, y - 12), (x + 2, y - 8)], blush)
    d.rounded_rectangle((9, y - 11, 33, y + 3), 6, light, ink)
    d.arc((10, y - 10, 32, y + 1), 183, 355, coat, 2)
    d.rounded_rectangle((12, y - 3, 30, y + 2), 3, cream)
    if skin != 1:
        for x in (18, 21, 24):
            d.line((x, y - 10, x, y - 8 + (x == 21)), shade, 2)
    for sign in (-1, 1):
        x = 21 + 6 * sign
        if pose == "angry":
            d.ellipse((x - 2, y - 7, x + 2, y - 4), ink)
            d.line((x - sign * 3, y - 6, x + sign * 2, y - 9), ink, 2)
        elif pose == "surprise":
            d.ellipse((x - 2, y - 8, x + 2, y - 4), ink)
            d.point((x - 1, y - 7), PAPER)
        elif pose == "blink" or (pose == "wink" and sign == 1 and 1 <= frame <= 5):
            d.line([(x - 2, y - 5), (x, y - 6), (x + 2, y - 5)], ink, 2 if frame in (3, 4) else 1)
        elif joy or sleep or pose == "shy":
            d.line([(x - 2, y - 4), (x, y - (6 if joy else 3)), (x + 2, y - 4)], ink, 2)
        else:
            d.rounded_rectangle((x - 1, y - 7, x + 1, y - 4), 1, ink)
            d.point((x, y - 7), PAPER)
        d.line((x + sign, y - 2, x + 3 * sign, y - 2), blush, 2)
    gape = (0, 2, 3, 1, 0, 3, 2, 0)[frame]
    if pose in ("talk", "eat") and gape:
        d.ellipse((19, y - 2, 23, y + gape - 1), "#8B3651", ink)
        if gape > 1:
            d.line((20, y + gape - 2, 22, y + gape - 2), "#FF9FA1")
    elif pose in ("angry", "surprise"):
        d.ellipse((20, y - 3, 22, y), blush, ink)
    else:
        d.line([(19, y - 1), (21, y - 2), (23, y - 1)], ink)
    if pose == "tilt":
        face = face.rotate(-5 * beat, center=(21, y - 3))
    if pose == "dance":
        face = face.rotate(6 * sway, center=(21, y - 3))
    out.alpha_composite(face)
    d = ImageDraw.Draw(out)
    d.rectangle((14, y + 3, 28, y + 4), scarf)
    d.rectangle((16, y + 5, 18, y + 7), scarf)
    if pose == "eat":
        # Bring each snack up to the mouth at the top of the chew cycle.
        sy = y + 6 - beat
        if skin == 0:
            d.ellipse((17, sy - 2, 25, sy + 5), "#F1A54A", ink)
            d.rounded_rectangle((16, sy - 3, 26, sy), 1, "#914D32", ink)
            d.line((21, sy - 3, 22, sy - 5), ink)
        elif skin == 1:
            d.polygon([(17, sy - 1), (25, sy - 1), (21, sy + 6)], "#FF863C", ink)
            d.line([(18, sy - 4), (21, sy - 2), (24, sy - 4)], "#4D9D52", 2)
        else:
            d.polygon([(24, sy + 1), (30, sy - 2), (30, sy + 4)], "#4DA5D7", ink)
            d.ellipse((14, sy - 2, 26, sy + 5), "#71D2FA", ink)
            d.point((17, sy + 1), ink)
            d.line((21, sy, 23, sy + 2), "#3A8FD0", 2)
    for sign in (-1, 1):
        x, hand = 21 + sign * 8, y + 6
        radius = 2
        if pose == "wave" and sign == 1:
            x, hand = 31 + sway, hand - 8 + (frame % 2)
        elif pose == "highfive" and sign == 1:
            x, hand, radius = 31, hand - 2 * beat, 2 + beat // 2
        elif pose == "stretch":
            x, hand = 21 + sign * (8 + beat), hand - beat
        elif pose == "talk" and sign == 1:
            x, hand = 30 + sway, hand - 2 - gape
        elif pose == "eat":
            x, hand = 21 + sign * 4, sy + (5 if skin == 2 else 3)
        elif pose == "play" and sign == 1:
            x, hand = 33, hand - 4 - beat
        elif pose == "wake":
            hand -= beat * 2
        elif pose in ("hug", "heart", "shy"):
            x = 21 + sign * (7 - beat)
            hand -= beat if pose == "shy" else 1
        elif pose == "dance":
            hand -= 4 + sign * sway
        elif joy and sign == 1 and frame < 5:
            hand -= 4
        elif pose == "wink" and sign == -1:
            hand -= beat
        if abs(x - 21) > 9 or hand < y + 3:
            pts = [(21 + sign * 7, y + 7), (x, hand)]
            d.line(pts, ink, 4)
            d.line(pts, coat, 2)
        d.rounded_rectangle(
            (x - radius, hand - radius, x + radius, hand + radius), radius, light, ink
        )
        if radius > 2:
            d.ellipse((x - 1, hand - 1, x + 1, hand + 1), blush)
    if pose == "play":
        bx, by = 34, 17 - lift - 2 * beat
        d.ellipse((bx - 3, by - 3, bx + 3, by + 3), "#FE7C51", ink)
        d.arc((bx - 3, by - 3, bx + 1, by + 3), -75, 75, cream)
        d.point((bx - 1, by - 1), PAPER)
    elif sleep:
        for x, h, z in ((2, 9 - beat // 2, 4), (7, 3 - beat // 2, 3)):
            d.line([(x, h), (x + z, h), (x, h + z), (x + z, h + z)], "#455B9B")
    elif pose in ("joy", "heart", "hug", "done"):
        h = 4 - min(2, lift // 2)
        d.polygon(
            [(1, h), (3, h - 2), (5, h), (7, h - 2), (9, h), (9, h + 2), (5, h + 6), (1, h + 2)],
            "#FA5879",
            "#A63659",
        )
    elif pose == "angry":
        d.line([(3, 4), (5, 7), (8, 5), (7, 10)], "#DB3C57", 2)
    elif pose in ("dance", "wink", "surprise", "wake"):
        y = 6 + sway
        d.line((3, y, 9, y), "#FFCA44", 2)
        d.line((6, y - 3, 6, y + 3), "#FFCA44", 2)
        d.point((6, y), PAPER)
    return out.resize((76, 88) if panel else (95, 110), Image.Resampling.NEAREST)


@lru_cache(maxsize=len(_NAMES))
def _avatar(skin):
    if skin >= CAT:
        return companion(skin, "idle", 0, size=(42, 48))
    return _pet(skin, "idle", 0, True).resize((42, 48), Image.Resampling.NEAREST)


def _indicator(draw, x, y, status):
    # Camera silhouette and text remain present even while the companion talks.
    active = status in ("on", "starting")
    tint = TEAL if active else MUTED if status == "off" else AMBER
    draw.rounded_rectangle((x, y - 6, x + 14, y + 6), 3, tint)
    draw.polygon([(x + 14, y - 2), (x + 20, y - 6), (x + 20, y + 6), (x + 14, y + 2)], tint)
    if active:
        draw.ellipse((x + 3, y - 3, x + 9, y + 3), "#FB5847", PAPER)
    else:
        draw.line((x - 1, y - 9, x + 17, y + 9), PAPER, 4)
        draw.line((x - 1, y - 9, x + 17, y + 9), tint, 2)
    _text(draw, x + 26, y, _STATES[status][0], 16, tint, 94)


def _lines(message):
    """Fit the actual message into two rows, preferring a natural phrase break."""
    font = _font(_BODY_SIZE)
    width = _BODY_WIDTH
    if font.getlength(message) <= width:
        return (message,)
    lo, hi = 1, len(message)
    while lo < hi:
        m = (lo + hi + 1) // 2
        if font.getlength(message[:m]) <= width:
            lo = m
        else:
            hi = m - 1
    # Keep Chinese punctuation with the preceding phrase and avoid orphaned tails.
    marks = "，。！？、；：,.!?;: "
    n = lo
    if font.getlength(message[n:]) <= width:
        for i in range(n, 1, -1):
            if message[i - 1] in marks and font.getlength(message[i:].lstrip()) <= width:
                n = i
                break
        else:
            if len(message) - n < 3:
                n = max(1, (len(message) + 1) // 2)
                if font.getlength(message[n:]) > width:
                    n = lo
    if n > 1 and message[n] in marks.strip():
        if message[n] in "，、,；;" and font.getlength(message[n - 1 :]) > width:
            # A line break already separates these clauses.
            return message[:n].rstrip(), _fit(message[n + 1 :].lstrip(), width, font)
        n -= 1
    return message[:n].rstrip(), _fit(message[n:].lstrip(), width, font)


def _recognized(hand, waves):
    if hand == "wave" and waves > 1:
        return f"连续挥手 {waves} 次"
    return "识别到" + _HANDS[hand]


def _badges(draw, status, cloud, reply):
    """Two persistent glyphs share the text baselines, with no extra status row."""
    active = status in ("on", "starting")
    tint = TEAL if active else MUTED if status == "off" else AMBER
    draw.rounded_rectangle((16, 19, 30, 32), 3, tint)
    draw.polygon([(30, 24), (36, 20), (36, 31), (30, 28)], tint)
    if active:
        draw.ellipse((19, 22, 26, 29), "#FB5847", PAPER)
    else:
        draw.line((15, 17, 34, 35), PAPER, 5)
        draw.line((15, 17, 34, 35), tint, 2)
    if status == "off":
        # The pet remains interactive with its camera off.
        heart = "#CE5078"
        draw.ellipse((17, 48, 26, 57), heart)
        draw.ellipse((25, 48, 34, 57), heart)
        draw.polygon(((17, 53), (34, 53), (26, 63)), heart)
    elif status != "on":
        draw.ellipse((18, 47, 34, 63), outline=tint, width=2)
        if status in ("busy", "starting"):
            draw.line([(26, 50), (26, 55), (30, 57)], tint, 2)
        else:
            draw.line((26, 50, 26, 56), tint, 2)
            draw.ellipse((25, 58, 27, 60), tint)
    elif cloud:
        draw.ellipse((16, 52, 26, 62), BLUE)
        draw.ellipse((20, 47, 32, 59), BLUE)
        draw.ellipse((27, 52, 37, 62), BLUE)
        draw.rectangle((21, 54, 32, 62), BLUE)
        if reply:
            draw.line([(22, 55), (25, 58), (31, 52)], PAPER, 2)
    else:
        draw.polygon([(16, 55), (26, 46), (36, 55), (34, 55), (34, 63), (18, 63), (18, 55)], TEAL)
        draw.rectangle((24, 56, 28, 63), PAPER)


@lru_cache(maxsize=1)
def _bubble(status, cloud, msg, source, hand="", waves=0):
    """The 220 x 88 tile is independent of the pet pose, page and wallpaper."""
    layer = Image.new("RGBA", (220, 88))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((8, 3, 219, 86), 20, fill=(19, 46, 59, 56))
    d.rounded_rectangle((8, 0, 219, 83), 20, fill=PAPER)
    d.polygon([(0, 53), (12, 40), (12, 56)], PAPER)
    guided = hand in ("hand", "partial") and not (msg and source == "touch")
    reply = bool(msg and source == "cloud" and not guided)
    _badges(d, status, cloud, reply)
    d.line([(205, 36), (210, 42), (205, 48)], MUTED, 2)
    hint_color = MUTED
    if status != "on":
        label = _MODES["off"][0] if status == "off" else _STATES[status][0]
        line = msg or label
        hint = label if msg else "点宠物玩，长按抱抱"
    elif guided:
        line, hint = _GUIDE[hand][:2]
    else:
        line = msg or _STATES["on"][1]
        hint_color = BLUE if cloud else TEAL
        hint = ("云端回应" if reply else "云端开" if cloud else "仅本地") + " · 点此取景"
        if hand in _HANDS:
            if not msg:
                line = _recognized(hand, waves)
            else:
                hint = _recognized(hand, waves)
    content = (_fit(line, _BODY_WIDTH, _font(_BODY_SIZE)),) if waves > 1 and msg else _lines(line)
    _text(d, 42, 25, content[0], _BODY_SIZE, INK)
    if len(content) == 2:
        _text(d, 42, 55, content[1], _BODY_SIZE, INK)
    else:
        _text(d, 42, 55, hint, 15, hint_color, _BODY_WIDTH)
    return layer


class _NativePanelRaster:
    """Retain only the generated background and coverage, never live pixels."""

    __slots__ = ("base", "mask")

    def __init__(self, pic):
        self.base = pic.tobytes()
        self.mask = _rounded(*_SIZE, 13).tobytes()

    def frame(self, preview):
        return _panel29(self.base, preview, self.mask)


class _PanelRaster:
    """An immutable scanout template. Only generated artwork may enter it."""

    __slots__ = ("gaps", "back")

    def __init__(self, pic):
        x, y = _PREVIEW_XY
        w, h = _SIZE
        self.back = pic.crop((x, y, x + w, y + h))
        raw = memoryview(pic.tobytes())
        stride = pic.width * 3
        gaps = []
        end = 0
        for row in range(y, y + h):
            start = row * stride + x * 3
            gaps.append(raw[end:start])
            end = start + w * 3
        gaps.append(raw[end:])
        self.gaps = tuple(gaps)

    def frame(self, preview):
        # Blend the same antialiased corners as the full Pillow path. Assemble
        # the panel in a single allocation, keeping every live span local.
        w, h = _SIZE
        tile = self.back.copy()
        tile.paste(Image.frombytes("RGB", _SIZE, preview), (0, 0), _rounded(w, h, 13))
        rgb = memoryview(tile.tobytes())
        stride = w * 3
        spans = [None] * (2 * h + 1)
        spans[::2] = self.gaps
        spans[1::2] = [rgb[i : i + stride] for i in range(0, len(rgb), stride)]
        return b"".join(spans)


def _template(pic, live, packed):
    if not packed:
        return pic
    if not live:
        return pic.tobytes()
    return _NativePanelRaster(pic) if _panel29 is not None else _PanelRaster(pic)


def _compose(surface, live, preview, packed):
    # Only the output may contain a real preview, including in the Pillow fallback.
    if packed:
        return surface.frame(preview) if live else surface
    pic = surface.copy()
    if live:
        pic.paste(Image.frombytes("RGB", _SIZE, preview), _PREVIEW_XY, _rounded(*_SIZE, 13))
    return pic


@lru_cache(maxsize=1)
def _panel_surface(
    status, cloud, skin, quota, hand, live, waves=0, skin_error=False, packed=False, share=False
):
    # Cache only the interface. The live RGB buffer must never reach the cache.
    pic = Image.new("RGB", (640, 480), PAGE)
    d = ImageDraw.Draw(pic)
    _box(pic, (23, 12, 157, 70), PAPER, 18)
    _center(
        d, 90, 28, "保存失败" if skin_error else _NAMES[skin], 20, AMBER if skin_error else INK, 121
    )
    _indicator(d, 39 if len(_STATES[status][0]) >= 4 else 48, 55, status)
    for i, ((x, y, r, b), _) in enumerate(_PICKER):
        _box(pic, (x, y, r - 1, b - 1), TEAL if i == skin else PAPER, 17)
        if i == skin:
            _box(pic, (x + 2, y + 2, r - 3, b - 3), SOFT, 15)
        avatar = _avatar(i)
        pic.paste(avatar, (x + 6, y + 5), avatar)
        if i == skin:
            d.ellipse((r - 18, b - 18, r - 2, b - 2), TEAL)
            d.line([(r - 14, b - 10), (r - 11, b - 7), (r - 6, b - 13)], PAPER, 2)
    _box(pic, (529, 12, 615, 70), PAPER, 18)
    _center(d, 572, 41, "返回", 20)
    _box(pic, (23, 79, 617, 247), "#123F44", 21)
    _box(pic, (35, 91, 227, 235), "#0A3036", 13)
    selected = "off" if status == "off" else "cloud" if cloud else "local"
    if not live:
        avatar = _pet(skin, "heart", 3, panel=True)
        pic.paste(avatar, (93, 100), avatar)
        _center(d, 131, 209, "正在等画面" if status == "on" else _NAMES[skin], 17, PAPER)
    if status != "on":
        title = _STATES[status][1]
        detail = "回到桌面，轻点宠物换动作"
        tip = "长按宠物抱抱，点气泡切换模式"
    elif hand in _HANDS:
        title = _recognized(hand, waves)
        detail = _NAMES[skin] + "接住你的手势啦！"
        tip = "换个手势试试，或返回桌面互动"
    else:
        title, detail, tip = _GUIDE[hand]
    _text(d, 251, 118, title, 26, PAPER, 348)
    _text(d, 251, 161, detail, 20, "#ACEAD1", 348)
    _text(d, 251, 206, tip, 18, PAPER, 348)
    if selected == "cloud":
        _text(
            d,
            30,
            271,
            "自动发送事件与记忆摘要" if share else "只自动发事件类别，长按气泡关闭",
            17,
            INK,
            338,
        )
        _box(pic, (375, 254, 615, 287), CLOUD, 14)
        _center(
            d,
            495,
            271,
            f"近一小时剩余 {quota}/{LIMIT} 次" if quota else "额度已用完，仍可本地玩",
            16,
            BLUE,
            230,
        )
    else:
        _text(
            d,
            30,
            271,
            ("镜头已关" if selected == "off" else "画面仅本机处理")
            + "，开启云端陪伴后可使用视觉和语音。",
            17,
            MUTED,
            575,
        )
    for (box, key), label in zip(_ACTIONS, ("成长记忆", "看一眼", "读出来", "实时聊")):
        _box(pic, box, PAPER, 16, lift=True)
        _center(
            d,
            (box[0] + box[2]) // 2,
            323,
            label,
            19,
            TEAL if key == "memory" else BLUE if selected == "cloud" else MUTED,
            132,
        )
    for box, action in _CHOICES:
        name, note, ink, tint = _MODES[action]
        chosen = selected == action
        _box(pic, box, ink if chosen else tint, 19, lift=True)
        cx = (box[0] + box[2]) // 2
        if chosen:
            d.ellipse((cx - 60, 384, cx - 42, 402), PAPER)
            d.line([(cx - 56, 393), (cx - 52, 397), (cx - 46, 389)], ink, 2)
        _center(d, cx + 12 if chosen else cx, 393, name, 21, PAPER if chosen else ink, 132)
        _center(d, cx, 427, note, 15, PAPER if chosen else ink, 174)
    return _template(pic, live, packed)


def render(
    base,
    *,
    status,
    cloud,
    opened,
    message,
    source,
    pose,
    frame,
    skin,
    quota,
    hand="",
    preview=None,
    waves=0,
    skin_error=False,
    packed=False,
    share=False,
):
    """Closed desktop accepts the full RGB page or just its 640 x 122 header."""
    _clear_call()
    if status not in _STATES:
        status = "error"
    if status != "on" or not isinstance(hand, str) or (hand not in _HANDS and hand not in _GUIDE):
        hand = ""
    waves = min(99, waves) if hand == "wave" and type(waves) is int and waves > 1 else 0
    skin = skin if type(skin) is int and 0 <= skin < len(_NAMES) else 0
    if opened:
        quota = max(0, min(LIMIT, quota)) if type(quota) is int else 0
        live = status == "on" and isinstance(preview, bytes) and len(preview) == 192 * 144 * 3
        surface = _panel_surface(
            status, cloud, skin, quota, hand, live, waves, skin_error, packed, share
        )
        return _compose(surface, live, preview, packed)
    _panel_surface.cache_clear()
    pic = base.copy()
    # Motion and speech belong to the pet, even when the camera is unavailable.
    pet = _pet(skin, pose, int(frame) % 8)
    bubble = _bubble(status, cloud, _clean(message)[:64], source, hand, waves)
    pic.paste(pet, _PET_XY, pet)
    pic.paste(bubble, _BUBBLE_XY, bubble)
    return pic.tobytes() if packed else pic


_DETAILS = {
    "memory": "成长记忆",
    "forget": "清除这只伙伴的记忆？",
    "scene": "看一眼",
    "talk": "实时聊",
    "say": "读出来",
    "reading": "正在朗读",
    "live": "实时对话",
    "note": "陪伴提示",
    "sending": "正在看图",
}
_PRIMARY = {"forget": "确认清除", "scene": "发送这一张", "talk": "同意并开始", "say": "播放这句"}
_AUDIO = {
    "preparing": "正在交接音频设备",
    "connecting": "正在连接",
    "listening": "正在听你说",
    "speaking": "正在说话",
}
_BACK = (24, 380, 213, 451)
_GO = (225, 380, 616, 451)
_SHARE = (24, 259, 616, 360)


def sheet_hit(x, y, sheet):
    actions = [(_BACK, "back")]
    if sheet == "memory":
        actions.extend(((_GO, "clear"), (_SHARE, "share")))
    if sheet in _PRIMARY:
        actions.append((_GO, "approve"))
    if sheet == "live":
        actions.append((_GO, "interrupt"))
    for (l, t, r, b), key in actions:
        if l <= x < r and t <= y < b:
            return key


_CALL_STATES = {
    "preparing": "正在准备设备",
    "connecting": "正在连接云端",
    "listening": "可以直接说话",
    "speaking": "正在说话",
    "interrupted": "已手动打断",
    "interrupted_auto": "检测到插话",
}
_CONNECTED = ("listening", "speaking", "interrupted", "interrupted_auto")
_RED = "#B33646"
_MINT = "#9CF1CE"
_DIM = "#B1CCCE"
_DELAY = "#FFD28B"


def mic_key(mic):
    """Only the visible meter step and status flags invalidate a frame."""
    if (
        type(mic) is not tuple
        or len(mic) != 2
        or type(mic[0]) is not int
        or type(mic[1]) is not int
        or not 0 <= mic[1] < 16
    ):
        return -2, 0
    level, flags = mic
    if not 0 <= level <= 100:
        return -1, 0
    return (level * 21 + 99) // 100, flags


@lru_cache(maxsize=4)
def _mic_base(waiting, flags):
    """A local sound detector and two independent transport indicators."""
    box = Image.new("RGB", _MIC_SIZE, "#123F44")
    d = ImageDraw.Draw(box)
    near = bool(flags & 1)
    if waiting == -2:
        title, ink = "等待麦克风", _DIM
    elif waiting == -1:
        title, ink = "收音未更新", _DELAY
    elif near:
        title, ink = "检测到声音", _MINT
    else:
        title, ink = "麦克风安静", _DIM
    d.rounded_rectangle((7, 6, 17, 21), 5, ink)
    d.arc((3, 11, 21, 26), 0, 180, ink, 2)
    d.line((12, 26, 12, 30), ink, 2)
    d.line((7, 30, 17, 30), ink, 2)
    _text(d, 31, 18, title, 19, ink, 178)
    if waiting:
        _text(d, 1, 81, "正在开启收音" if waiting == -2 else "等待收音恢复", 17, ink, 208)
    else:
        sent = bool(flags & 2)
        answered = bool(flags & 4)
        lag = bool(flags & 8)
        up = _MINT if sent else _DIM
        down = _DELAY if lag else _MINT if answered else _DIM
        d.line([(2, 80), (8, 74), (14, 80)], up, 2)
        d.line((8, 75, 8, 89), up, 2)
        _text(d, 21, 81, "已发送" if sent else "待发送", 17, up, 60)
        d.line((86, 73, 86, 89), "#426369", 1)
        if lag:
            d.ellipse((98, 73, 114, 89), outline=down, width=2)
            d.line([(106, 76), (106, 81), (110, 84)], down, 2)
        else:
            d.line([(100, 82), (106, 88), (112, 82)], down, 2)
            d.line((106, 73, 106, 87), down, 2)
        _text(
            d,
            120,
            81,
            "音频有延迟" if lag else "云端有响应" if answered else "等待响应",
            17,
            down,
            90,
        )
    return box


@lru_cache(maxsize=1)
def _mic_tile(step, flags):
    # No PCM, preview or transcript enters the meter. Avoid re-rasterising
    # Chinese labels as the bar moves between the 21 discrete positions.
    box = _mic_base(min(0, step), flags).copy()
    d = ImageDraw.Draw(box)
    for i in range(21):
        ink = "#345C60" if i >= step else _DELAY if i >= 18 else _MINT
        d.rounded_rectangle((1 + i * 10, 42, 7 + i * 10, 57), 3, ink)
    return box.tobytes()


def _media_icons(d):
    # Microphone and camera. Keep the preview itself completely unobstructed.
    d.rounded_rectangle((399, 154, 409, 169), 5, _MINT)
    d.arc((395, 158, 413, 174), 0, 180, _MINT, 2)
    d.line((404, 174, 404, 178), _MINT, 2)
    d.line((399, 178, 409, 178), _MINT, 2)
    d.rounded_rectangle((393, 201, 408, 215), 3, _MINT)
    d.polygon([(409, 205), (415, 201), (415, 215), (409, 211)], _MINT)


@lru_cache(maxsize=8)
def _partner_tile(skin, pose, frame):
    """One eight-frame loop at most. No screen or camera bytes enter this cache."""
    tile = Image.new("RGB", _PARTNER_SIZE, "#123F44")
    _box(
        tile,
        (0, 0, 140, 144),
        ("#FFEDD8", "#F8E6EF", "#D7F5E9", "#DAE9FD", "#FFF1DC", "#D8EEFC")[skin],
        13,
    )
    if skin < CAT:
        # Preserve the 38 x 44 artwork on an integral 3x pixel grid.
        pet = _pet(skin, pose, frame, True).resize((114, 132), Image.Resampling.NEAREST)
        pos = (9, 6)
    elif skin == CAT:
        # Tuanzi only has the pre-rendered small bank. Never invoke the vector
        # renderer at video cadence. The newer characters have large banks too.
        pet = companion(skin, pose, frame).resize((118, 136), Image.Resampling.LANCZOS)
        pos = (11, 4)
    else:
        pet = companion(skin, pose, frame, size=(118, 136))
        pos = (11, 4)
    tile.paste(pet, pos, pet)
    return tile.tobytes()


_SUBTITLE_SIZE = (640, _SHARE[3] - _SHARE[1])
_SUBTITLE_X = 130
_SUBTITLE_WIDTH = 596 - _SUBTITLE_X
_SUBTITLE_FONT = 22


def _caption_break(text):
    """Fill one line within its measured width. No clipped suffix or ellipsis."""
    font = _font(_SUBTITLE_FONT)
    width = _SUBTITLE_WIDTH
    # Try a full row of square glyphs before measuring arbitrary mixed text.
    lo = min(len(text), width // _SUBTITLE_FONT)
    if font.getlength(text[:lo]) > width:
        lo, hi = 1, lo - 1
    elif lo == len(text):
        return lo
    elif font.getlength(text[: lo + 1]) > width:
        hi = lo
    else:
        lo, hi = lo + 1, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(text[:mid]) <= width:
            lo = mid
        else:
            hi = mid - 1
    if lo == len(text):
        return lo
    # Prefer a nearby phrase boundary, keeping commas and closers together.
    closing = "，。！？、；：,.!?;:）》」”’"
    for i in range(lo, max(1, lo // 2) - 1, -1):
        marks = closing + " " if i >= lo - 10 else "。！？!?;；"
        if text[i - 1] in marks and text[i] not in closing:
            return i
    while lo > 1 and (text[lo] in closing or text[lo - 1] in "（《「“‘"):
        lo -= 1
    return lo


def _caption_rows(text, start):
    """Keep the newest two lines. Advancing one token need not shift a line."""
    lines = []
    while start < len(text):
        end = start + _caption_break(text[start:])
        lines.append((start, text[start:end].strip()))
        start = end
        while start < len(text) and text[start] == " ":
            start += 1
    return lines[-2:]


def _draw_subtitle(skin, speaker, lines):
    band = Image.new("RGB", _SUBTITLE_SIZE, PAGE)
    _box(band, (24, 0, 616, 101), PAPER, 18)
    user = speaker == "user"
    ink, tint = (BLUE, CLOUD) if user else (TEAL, SOFT)
    _box(band, (38, 14, 112, 87), tint, 16)
    d = ImageDraw.Draw(band)
    if user:
        d.rounded_rectangle((70, 23, 80, 39), 5, ink)
        d.arc((66, 26, 84, 43), 0, 180, ink, 2)
        d.line((75, 43, 75, 47), ink, 2)
        d.line((70, 47, 80, 47), ink, 2)
    else:
        for i, h in enumerate((3, 7, 11, 6, 9, 5, 2)):
            x = 55 + 6 * i
            d.rounded_rectangle((x, 35 - h, x + 3, 35 + h), 2, ink)
    _center(d, 75, 65, "我" if user else _NAMES[skin], 18, ink, 67)
    for (_, line), y in zip(lines, [50] if len(lines) == 1 else [34, 66]):
        _text(d, _SUBTITLE_X, y, line, _SUBTITLE_FONT, INK, _SUBTITLE_WIDTH)
    return band.tobytes()


class _CaptionBand:
    """One transient strip of pixels, never text, separate from cached chrome."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.key = self.anchor = None
        self.pixels = b""

    def get(self, skin, speaker, caption):
        if not isinstance(caption, str) or not caption or speaker not in ("pet", "user"):
            self.clear()
            return b""
        # A snapshot may contain only the trailing 160 code points of a turn.
        # Remember a fingerprint for the visible start, never a transcript.
        raw = caption[-160:]
        key = (skin, speaker, len(raw), hash(raw))
        if self.key == key:
            return self.pixels
        text = _clean("".join(c for c in raw if c.isprintable() or c.isspace()))
        if not text:
            self.clear()
            return b""
        start = 0
        if self.anchor and self.key[:2] == key[:2] and self.key[2] <= key[2]:
            old, fingerprint = self.anchor
            for offset in range(min(old, len(text) - 16), -1, -1):
                if hash(text[offset : offset + 16]) == fingerprint:
                    start = offset
                    break
        lines = _caption_rows(text, start)
        first = lines[0][0]
        self.pixels = _draw_subtitle(skin, speaker, lines)
        self.key = key
        self.anchor = (
            (first, hash(text[first : first + 16])) if first and len(text) - first >= 16 else None
        )
        return self.pixels


_caption_band = _CaptionBand()


def _clear_call():
    _caption_band.clear()
    _call_surface.cache_clear()
    _partner_tile.cache_clear()
    _mic_base.cache_clear()
    _mic_tile.cache_clear()


def _patch_partner(raw, pet, xy=_PARTNER_XY, size=_PARTNER_SIZE):
    """Older frontends have a fixed one-tile compositor. Keep their ABI."""
    x, y = xy
    w, h = size
    src, tile = memoryview(raw), memoryview(pet)
    parts = []
    end = 0
    for j in range(h):
        start = ((y + j) * 640 + x) * 3
        parts.append(src[end:start])
        parts.append(tile[j * w * 3 : (j + 1) * w * 3])
        end = start + w * 3
    parts.append(src[end:])
    return b"".join(parts)


def _timer(pic, live, seconds):
    d = ImageDraw.Draw(pic)
    soon = live and seconds <= 10
    color = _RED if soon else TEAL
    pic.paste(PAGE, (453, 16, 617, 65))
    _box(pic, (453, 16, 617, 65), "#FFE4E4" if soon else SOFT, 21)
    d.ellipse((468, 27, 493, 52), outline="#E9B7BB" if soon else "#A3DCCB", width=3)
    if seconds:
        d.arc((468, 27, 493, 52), -90, -90 + 360 * seconds / _CALL_SECONDS, color, 3)
    d.line([(480, 32), (480, 40), (485, 43)], color, 2)
    _center(
        d,
        552,
        40,
        ("剩余 " if live else "最长 ") + f"{seconds // 60:02d}:{seconds % 60:02d}",
        19,
        color,
        113,
    )


class _CallTemplate:
    """Only refresh the 65-row header as the countdown changes.

    The first preview row is 91. Both native and Pillow paths keep the header
    entirely within the generated region and never read back a displayed frame.
    """

    __slots__ = ("surface", "seconds", "live")

    def __init__(self, pic, live, has_preview, packed):
        self.surface = (
            _NativePanelRaster(pic)
            if packed and (_panel44 is not None or _panel36 is not None or _panel35 is not None)
            else _template(pic, has_preview, packed)
        )
        self.live = live
        self.seconds = None

    def _stamp(self, raw):
        pixels = memoryview(raw)
        split = 640 * 65 * 3
        head = Image.frombytes("RGB", (640, 65), pixels[:split].tobytes())
        _timer(head, self.live, self.seconds)
        return b"".join((head.tobytes(), pixels[split:]))

    def at(self, seconds):
        if self.seconds != seconds:
            self.seconds = seconds
            target = self.surface
            if isinstance(target, _NativePanelRaster):
                target.base = self._stamp(target.base)
            elif isinstance(target, _PanelRaster):
                target.gaps = (self._stamp(target.gaps[0]),) + target.gaps[1:]
            elif isinstance(target, bytes):
                self.surface = self._stamp(target)
            else:
                _timer(target, self.live, seconds)
        return self.surface

    def compose(self, seconds, preview, pet, band=b"", meter=b""):
        target = self.at(seconds)
        if isinstance(target, _NativePanelRaster):
            if _panel44 is not None:
                return _panel44(target.base, preview, target.mask, pet, band, meter)
            if _panel36 is not None:
                raw = _panel36(target.base, preview, target.mask, pet, band)
                band = b""
            elif _panel35 is not None:
                raw = _panel35(target.base, preview, target.mask, pet)
            else:
                raw = _panel29(_patch_partner(target.base, pet), preview, target.mask)
        elif isinstance(target, _PanelRaster):
            raw = _patch_partner(target.frame(preview), pet)
        elif isinstance(target, bytes):
            raw = _patch_partner(target, pet)
        else:
            pic = _compose(target, bool(preview), preview, False)
            pic.paste(Image.frombytes("RGB", _PARTNER_SIZE, pet), _PARTNER_XY)
            if band:
                pic.paste(Image.frombytes("RGB", _SUBTITLE_SIZE, band), (0, _SHARE[1]))
            if meter:
                pic.paste(Image.frombytes("RGB", _MIC_SIZE, meter), _MIC_XY)
            return pic
        if meter:
            raw = _patch_partner(raw, meter, _MIC_XY, _MIC_SIZE)
        if not band:
            return raw
        pixels = memoryview(raw)
        return b"".join((pixels[: 640 * _SHARE[1] * 3], band, pixels[640 * _SHARE[3] * 3 :]))


@lru_cache(maxsize=1)
def _call_surface(skin, live, state, has_preview, packed, pending=False):
    """One generated template per state, excluding camera pixels."""
    pic = Image.new("RGB", (640, 480), PAGE)
    d = ImageDraw.Draw(pic)
    _box(pic, (23, 12, 80, 69), PAPER, 18)
    avatar = _avatar(skin)
    pic.paste(avatar, (31, 16), avatar)
    active = live and state in _CONNECTED
    _text(d, 95, 27, "和" + _NAMES[skin] + "实时聊", 25, INK, 190)
    if active:
        _box(pic, (288, 12, 414, 43), SOFT, 14)
        _text(d, 305, 27, "O5 · 全双工", 16, TEAL, 106)
        if pending:
            _text(d, 95, 57, "已授权麦克风和镜头，等待音视频上传", 16, MUTED, 345)
        else:
            _text(d, 95, 57, "持续上传麦克风音频", 16, MUTED, 149)
            d.ellipse((246, 55, 249, 58), MUTED)
            _text(d, 259, 57, "每秒上传 1 张画面", 16, MUTED, 169)
    else:
        _text(d, 95, 57, "MiniCPM-o 5  ·  全双工音视频", 16, MUTED, 345)
    _box(pic, (23, 79, 617, 247), "#123F44", 21)
    _box(pic, (35, 91, 227, 235), "#0A3036", 13)
    if not has_preview:
        _center(d, 131, 163, "等待镜头画面", 18, "#ACEAD1", 176)
    heading = _CALL_STATES[state] if live else "确认后连接云端"
    if pending and state == "listening":
        heading = "通话已接通"
    if live and state == "speaking":
        heading = _NAMES[skin] + heading
    _text(d, 392, 108 if active else 119, heading, 23, PAPER, 212)
    if not active:
        _media_icons(d)
        _text(d, 425, 165, "持续上传麦克风音频", 18, PAPER, 178)
        _text(d, 425, 207, "每秒上传 1 张画面", 18, PAPER, 178)

    _box(pic, _SHARE, PAPER, 18)
    if live:
        if active:
            d.ellipse((43, 283, 55, 295), _RED)
            _text(d, 67, 289, "通话中，可以随时开口打断我", 21, INK, 523)
        else:
            _text(d, 43, 289, "接通后可以直接说话，随时插话", 21, INK, 554)
        _text(d, 43, 330, "音量条显示本地收音。结束即关麦并恢复本地识别。", 17, MUTED, 555)
        _box(pic, _BACK, _RED, 18, lift=True)
        _center(d, 118, 415, "结束通话", 22, PAPER, 164)
        _box(pic, _GO, SOFT, 18, lift=True)
        _center(d, 420, 415, "打断回复", 21, TEAL, 342)
    else:
        _text(d, 43, 289, "当前仅本机预览。开始后会开麦并播放回复。", 20, INK, 555)
        _text(d, 43, 330, "仅授权这一次，可能消耗积分。离开即关麦，恢复本地识别。", 17, MUTED, 555)
        _box(pic, _BACK, PAPER, 18, lift=True)
        _center(d, 118, 415, "返回", 21, INK, 164)
        _box(pic, _GO, TEAL, 18, lift=True)
        _center(d, 420, 415, _PRIMARY["talk"], 22, PAPER, 342)
    return _CallTemplate(pic, live, has_preview, packed)


def detail(
    skin,
    sheet,
    notice,
    audio,
    stats,
    share,
    spoken,
    rgb,
    *,
    remaining=300,
    packed=False,
    pose="idle",
    frame=0,
    caption="",
    speaker="pet",
    mic=None,
):
    """An ephemeral surface. The frozen scene is deliberately never cached."""
    if sheet in ("talk", "live"):
        _panel_surface.cache_clear()
        valid = isinstance(rgb, bytes) and len(rgb) == 192 * 144 * 3
        live = sheet == "live"
        seconds = (
            max(0, min(_CALL_SECONDS, remaining))
            if live and type(remaining) is int
            else _CALL_SECONDS
        )
        state = audio if live and type(audio) is str and audio in _CALL_STATES else "preparing"
        skin = skin if type(skin) is int and 0 <= skin < len(_NAMES) else 0
        pose = pose if type(pose) is str and pose in _POSES else "idle"
        frame = frame % 8 if type(frame) is int else 0
        pet = _partner_tile(skin, pose, frame)
        step, flags = mic_key(mic)
        if state in _CONNECTED and step != -2 and not flags & 2:
            surface = _call_surface(skin, live, state, valid, packed, True)
        else:
            surface = _call_surface(skin, live, state, valid, packed)
        band = _caption_band.get(
            skin, speaker, caption if state in ("listening", "speaking") else ""
        )
        meter = _mic_tile(step, flags) if state in _CONNECTED else b""
        return surface.compose(seconds, rgb if valid else b"", pet, band, meter)
    _clear_call()
    pic = Image.new("RGB", (640, 480), PAGE)
    d = ImageDraw.Draw(pic)
    _text(d, 29, 46, _DETAILS[sheet], 28, INK, 429, strong=True)
    _box(pic, (460, 20, 616, 71), SOFT, 19)
    _center(d, 538, 45, _NAMES[skin], 20, TEAL, 138)
    _box(pic, (24, 87, 616, 242), "#123F44", 23)
    if sheet == "scene" and rgb:
        pic.paste(Image.frombytes("RGB", _SIZE, rgb), (33, 92), _rounded(*_SIZE, 13))
    else:
        pose = {"forget": "shy", "reading": "joy", "say": "wink"}.get(sheet, "heart")
        avatar = _pet(skin, pose, 3)
        pic.paste(avatar, (78, 110), avatar)
    if sheet == "memory":
        first = stats["mood"] + "  ·  " + stats["bond"]
        second = f"互动 {stats['count']} 次  ·  相伴 {stats['days']} 天"
        third = "习惯  " + stats["habit"] + "    等级  Lv." + str(stats["level"])
        if stats["quiet"]:
            third += "  ·  安静"
        line1 = "六只伙伴共享摘要开关    " + ("已开启" if share else "已关闭")
        line2 = "点此切换。仅向云端发心情、关系、常玩动作和时段"
    elif sheet == "scene":
        first, second, third = "只发送左边这一帧", "MiniCPM-V 理解场景", "预览 15 秒后失效"
        line1, line2 = "请先核对画面，避开人脸和隐私信息。", "确认后上传一张缩略图，可能消耗积分。"
    elif sheet == "say":
        first, second, third = "用伙伴的声音说", spoken[:13], spoken[13:]
        line1, line2 = (
            "仅把这句话发给 VoxCPM2，并用扬声器播放。",
            "不开麦，播放时暂停镜头。可能消耗积分。",
        )
    elif sheet == "forget":
        first, second, third = (
            "只清除" + _NAMES[skin] + "的记忆",
            "包括互动、关系和习惯",
            "保留原有养成等级",
        )
        line1, line2 = "此操作无法撤销。", "其他伙伴的记忆不受影响。"
    elif sheet == "reading":
        first, second, third = _AUDIO.get(audio, "准备中"), "镜头已暂停", "仅播放 · 未开麦"
        line1 = "正在合成或播放伙伴的声音。"
        line2 = "点「结束」立即停止，桌面会恢复识别。"
    elif sheet == "sending":
        first, second, third = "我在看这张图", "只处理已确认的一帧", "准备好会回到桌面"
        line1, line2 = "画面不会保存到相册。", "返回可停止等待，已发送的请求无法撤回。"
    else:
        first, second, third = notice, "", ""
        line1, line2 = "在宠物面板可以更换伙伴和陪伴模式。", "长按桌面气泡可关闭镜头和云端。"
    _text(d, 244, 124, first, 22, PAPER, 360)
    _text(d, 244, 166, second, 20, "#ACEAD1", 360)
    _text(d, 244, 207, third, 18, PAPER, 360)
    _box(pic, _SHARE, SOFT if sheet == "memory" and share else PAPER, 18)
    _text(d, 43, 290, line1, 20, TEAL if sheet == "memory" else INK, 555)
    _text(d, 43, 330, line2, 17, MUTED, 555)
    stop = sheet == "reading"
    _box(pic, _BACK, "#B8464E" if stop else PAPER, 18, lift=True)
    _center(d, 118, 415, "结束" if stop else "返回", 21, PAPER if stop else INK, 152)
    if sheet in _PRIMARY or sheet == "memory":
        caution = sheet in ("memory", "forget")
        _box(
            pic,
            _GO,
            ("#F9E3DF" if sheet == "memory" else "#B8464E") if caution else TEAL,
            18,
            lift=True,
        )
        _center(
            d,
            420,
            415,
            _PRIMARY.get(sheet, "清除这只伙伴的记忆"),
            20,
            "#953940" if sheet == "memory" else PAPER,
            363,
        )
    return pic.tobytes() if packed else pic
