"""Stateless 640×480 desktop transitions. No I/O, fonts or retained frame buffers."""

from math import cos, pi, sin
import sys
from PIL import Image, ImageDraw

_waiting29 = (
    getattr(__import__("_pinealoop27"), "waiting29", None)
    if "_pinealoop27" in sys.builtin_module_names
    else None
)

# The desktop loading card is x=20..619, y=69..347, with a 76 px icon.
_ICON = (282, 88, 358, 164)
_NEAREST = Image.Resampling.NEAREST


def _smooth(x):
    t = min(1.0, max(0.0, x))
    return t * t * (3 - 2 * t)


def _mix(a, b, t):
    return round(a + (b - a) * t)


def _origin(center):
    if center is None:
        return 320, 240
    return max(0, min(639, round(center[0]))), max(0, min(479, round(center[1])))


def opening(home, loading, center, progress):
    """Lift the selected launcher tile and unfold it into the white loading card."""
    p = progress
    if p <= 0:
        return home.copy()
    if p >= 1:
        return loading.copy()
    x, y = _origin(center)
    # Separate the grid from the stationary clock panorama. An integer lookup
    # table fades the grid without a full-screen RGBA mask or duplicate glyphs.
    move = 1 - (1 - p) ** 3
    expand = _smooth(p / 0.87)
    tint = _smooth((p - 0.10) / 0.77)
    base = loading.getpixel((318, 370))
    if tint >= 1:
        out = loading.copy()
    else:
        out = home.copy()
        if tint > 0:
            lut = [_mix(i, end, tint) for end in base for i in range(256)]
            out.paste(home.crop((0, 122, 640, 480)).point(lut), (0, 122))
            for roi in ((0, 10, 236, 104), (551, 17, 622, 86)):
                # Extend the sky below the loading card's top edge, so no
                # stationary white fragments show through the moving card.
                l, t, r, b = roi
                clean = loading.crop(roi)
                sky = loading.crop((l, 67, r, 68)).resize((r - l, b - 68), _NEAREST)
                clean.paste(sky, (0, 68 - t))
                out.paste(Image.blend(home.crop(roi), clean, tint), roi)
            if p > 0.62:
                roi = (273, 389, 367, 430)
                out.paste(
                    Image.blend(out.crop(roi), loading.crop(roi), _smooth((p - 0.62) / 0.25)), roi
                )
    d = ImageDraw.Draw(out)
    # Remove the old glyph and title before lifting them out of the grid.
    if center is not None and tint < 1:
        d.rectangle((x - 71, y - 46, x + 71, y + 81), fill=base)
    cx = _mix(x, 320, move)
    cy = _mix(y + 16, 209, move)
    hw = _mix(71, 300, expand)
    hh = _mix(62, 139, expand)
    left, top, right, bottom = cx - hw, cy - hh, cx + hw, cy + hh
    if expand < 1:
        d.rounded_rectangle((left, top + 3, right, bottom + 3), radius=25, fill="#CBDCE0")
        d.rounded_rectangle(
            (left, top, right, bottom), radius=24, fill="#FFFFFF", outline="#CBDCE0"
        )
    else:
        # Preserve the exact antialiased edges of the target at the end.
        d.rectangle((40, 83, 599, 323), fill="#FFFFFF")
    # The icon grows briefly then settles. Small local sprites use nearest
    # sampling; text is revealed in native resolution and never rescaled.
    side = round(64 + 12 * expand + 16 * sin(pi * p) ** 2)
    pic = loading.crop(_ICON)
    if side != 76:
        pic = pic.resize((side, side), _NEAREST)
    iy = cy - round(16 + 67 * expand)
    out.paste(pic, (cx - side // 2, iy - side // 2))

    reveal = _smooth((p - 0.40) / 0.49)
    if reveal > 0:
        lo, hi = max(left + 24, 40), min(right - 24, 600)
        dy = round((1 - reveal) * 10)
        end = min(323, bottom - 16 - dy)
        start = max(179, iy + side // 2 + 2 - dy)
        if hi > lo and end > start:
            words = loading.crop((lo, start, hi, end))
            if reveal < 1:
                words = Image.blend(Image.new("RGB", words.size, "white"), words, reveal)
            out.paste(words, (lo, start + dy))
    return out


def waiting(loading, seconds):
    """Animate only the 84×40 indicator region, leaving the loading image untouched."""
    out = loading.copy()
    if seconds <= 0:
        return out
    out.paste(_pulses(loading.getpixel((320, 390)), seconds), (278, 389))
    return out


def _pulses(background, seconds):
    scale = 3
    dots = Image.new("RGB", (84 * scale, 40 * scale), background)
    d = ImageDraw.Draw(dots)
    phase = (seconds % 1.2) * (2 * pi / 1.2)
    for i in range(3):
        pulse = (0.5 + 0.5 * cos(phase - i * 2 * pi / 3)) ** 1.45
        c = tuple(_mix(a, b, pulse) for a, b in zip((188, 220, 214), (8, 118, 102)))
        x = (21 + 20 * i) * scale
        y = round((22 - 6 * pulse) * scale)
        r = round((4.75 + 2.5 * pulse) * scale)
        d.ellipse((x - r, y - r, x + r, y + r), fill=c)
    return dots.resize((84, 40), Image.Resampling.BOX)


def waiting_rgb(loading, seconds):
    """Reuse the native opening endpoint. Repack only the 84 × 40 dot patch."""
    if len(loading) != 640 * 480 * 3:
        raise ValueError("Invalid opening frame")
    if seconds <= 0:
        return loading
    if _waiting29 is not None and isinstance(loading, bytes):
        return _waiting29(loading, seconds)
    offset = 3 * (390 * 640 + 320)
    pulse = _pulses(tuple(loading[offset : offset + 3]), seconds)
    dots = memoryview(pulse.tobytes())
    source = memoryview(loading)
    chunks = []
    prev = 0
    for i in range(40):
        start = ((389 + i) * 640 + 278) * 3
        chunks.extend((source[prev:start], dots[i * 252 : (i + 1) * 252]))
        prev = start + 252
    chunks.append(source[prev:])
    return b"".join(chunks)


def release(t, slope):
    """Hermite segment in pixel space. Carry forward flick speed, brake at rest."""
    # A slope between 0 and 3 is sufficient for monotonic convergence.
    return t * t * (3 - 2 * t) + min(2.4, max(0.0, slope)) * t * (1 - t) * (1 - t)


def returning(last, home, center, progress):
    """Collapse the foreground towards its icon. Fade only the shrinking rectangle."""
    p = progress
    if p <= 0:
        return last.copy()
    if p >= 1:
        return home.copy()
    x, y = _origin(center)
    amount = _smooth(1 - (1 - p) ** 1.5)
    # Preserve the app's aspect ratio. Never resize an entire frame with an
    # antialiasing filter or keep a reference to a previous application's pixels.
    w = _mix(640, 80, amount)
    h = round(w * 0.75)
    cx, cy = _mix(320, x, amount), _mix(240, y, amount)
    l = max(0, min(640 - w, cx - w // 2))
    t = max(0, min(480 - h, cy - h // 2))
    stamp = last.resize((w, h), _NEAREST)
    fade = _smooth((amount - 0.46) / 0.54)
    if fade > 0:
        stamp = Image.blend(stamp, home.crop((l, t, l + w, t + h)), fade)
    out = home.copy()
    radius = min(h // 3, round(32 * amount))
    if radius < 2:
        out.paste(stamp, (l, t))
    else:
        # Blit straight spans and mask just the corners, not the whole screen.
        out.paste(stamp, (l, t))
        corner = Image.new("L", (2 * radius, 2 * radius), 255)
        ImageDraw.Draw(corner).ellipse((0, 0, 2 * radius - 1, 2 * radius - 1), fill=0)
        for i in (0, 1):
            for j in (0, 1):
                px = l + i * (w - radius)
                py = t + j * (h - radius)
                patch = home.crop((px, py, px + radius, py + radius))
                mask = corner.crop((i * radius, j * radius, (i + 1) * radius, (j + 1) * radius))
                out.paste(patch, (px, py), mask)
    return out


def pressed(home, rect, held=False):
    """A tactile inset on the original grid, without drawing new fonts."""
    x, y, r, b = rect
    out = home.copy()
    d = ImageDraw.Draw(out)
    # Scale the selected icon only. Sampling the desktop rectangle would
    # move the wallpaper under the tile even on a cancelled press.
    if "icons" in home.info:
        box = (x + 30, y + 5, x + 112, y + 90)
        source = Image.frombuffer("RGBA", (640, 265), home.info["icons"], "raw", "RGBA", 0, 1)
        wall = Image.frombytes("RGB", (640, 265), home.info["wall"])
        crop = (box[0], box[1] - 122, box[2], box[3] - 122)
        out.paste(wall.crop(crop), box)
        inset = 5 if held else 3
        icon = source.crop(crop).resize((82 - 2 * inset, 85 - 2 * inset), Image.Resampling.BILINEAR)
        out.paste(icon, (box[0] + inset, box[1] + inset), icon)
        if held:
            d.rounded_rectangle((x, y, r - 1, b - 1), radius=21, outline="#FFD395", width=3)
        return out
    stamp = home.crop((x + 9, y + 7, r - 9, b - 8))
    w, h = stamp.size
    # Keep the wallpaper visible when the icon is pressed.
    if held:
        ink = "#FFD395"
    else:
        ink = "#8AF4DD"
    d.rounded_rectangle((x, y, r - 1, b - 1), radius=21, outline=ink, width=3)
    out.paste(stamp.resize((w - 6, h - 6), Image.Resampling.BILINEAR), (x + 12, y + 10))
    return out


def planes(old, new):
    if "icons" in old.info and "icons" in new.info:
        return old.info["icons"], new.info["icons"], old.info["wall"]
    return None


def paging(old, new, direction, progress):
    """Slide the icon grid laterally while keeping the clock and nav bar anchored."""
    if progress <= 0:
        return old.copy()
    if progress >= 1:
        return new.copy()
    t = _smooth(progress)
    shift = _mix(0, 640, t)
    out = old.copy() if t < 0.5 else new.copy()
    if direction > 0:
        left, a, b = old, shift, 640
        right, c, d = new, 0, shift
    else:
        left, a, b = new, 640 - shift, 640
        right, c, d = old, 0, 640 - shift
    layers = planes(old, new)
    if layers:
        out.paste(Image.frombytes("RGB", (640, 265), layers[2]), (0, 122))
        for page, x0, x1, at in ((left, a, b, 0), (right, c, d, b - a)):
            if x0 < x1:
                layer = Image.frombuffer(
                    "RGBA", (640, 265), page.info["icons"], "raw", "RGBA", 0, 1
                )
                part = layer.crop((x0, 0, x1, 265))
                out.paste(part, (at, 122), part)
        out.info.pop("icons", None)
        out.info.pop("wall", None)
    else:
        # External callers can still use this function with opaque test cards.
        if b > a:
            out.paste(left.crop((a, 122, b, 387)), (0, 122))
        if d > c:
            out.paste(right.crop((c, 122, d, 387)), (b - a, 122))
    area = (0, 397, 640, 474)
    out.paste(Image.blend(old.crop(area), new.crop(area), t), area)
    return out
