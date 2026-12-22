"""Procedural Naiwa sprites for the offline PineaDesk asset compiler.

The head and belly share one height field. Hands, feet and fingers have their
own joints and rounded surfaces. Coordinates are in a 110 x 128 design space.
Only the baked RGBA frames are needed on the camera board.
"""

from math import cos, sin, pi, floor, ceil
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S = 3
W, H = 110, 128
INK = "#794219"
PINK = "#FF6275"


def _pts(pts):
    return [(round(x * S), round(y * S)) for x, y in pts]


def _line(d, color, width, *pts):
    d.line(_pts(pts), color, max(1, round(width * S)), joint="curve")


def _ellipse(d, x, y, w, h, color):
    d.ellipse(_pts(((x - w, y - h), (x + w, y + h))), color)


def _poly(d, color, *pts):
    d.polygon(_pts(pts), color)


def _ramp(values, colors):
    c = np.array(colors, "f")
    return np.stack([np.interp(values, c[:, 0], c[:, i]) for i in (1, 2, 3)], 2).astype("uint8")


_GOLD = _ramp(
    np.arange(256, dtype="f")[None, :] / 255,
    [
        (0, 190, 77, 9),
        (0.13, 230, 126, 11),
        (0.30, 249, 162, 20),
        (0.52, 255, 195, 36),
        (0.69, 255, 211, 55),
        (0.84, 255, 226, 69),
        (0.95, 255, 241, 99),
        (1, 255, 251, 145),
    ],
)[0]


def _window(box):
    left, top, right, bottom = box
    left, top = floor(left * S), floor(top * S)
    right, bottom = ceil(right * S), ceil(bottom * S)
    x = (np.arange(left, right, dtype="f")[None, :] + 0.5) / S
    y = (np.arange(top, bottom, dtype="f")[:, None] + 0.5) / S
    return (left, top), x, y


def _surface(canvas, at, height, mask, ambient=0.0, shadow=False):
    # World-space lights stay fixed while a joint changes its orientation.
    dy, dx = np.gradient(height)
    dx *= S
    dy *= S
    nz = 1 / np.sqrt(1 + dx * dx + dy * dy)
    light = (0.27 * dx + 0.78 * dy + 0.58) * nz
    rim = (1 - nz) ** 2
    value = 0.49 + 0.39 * light + 0.13 * rim + ambient
    a = np.empty((*height.shape, 4), dtype="uint8")
    a[:, :, :3] = _GOLD[np.clip(value * 255, 0, 255).astype("uint8")]
    a[:, :, 3] = mask * 255
    sprite = Image.fromarray(a)
    if shadow:
        off = (at[0] + S, at[1] + round(2.5 * S))
        shape = sprite.getchannel("A").filter(ImageFilter.GaussianBlur(2.6 * S))
        ao = Image.new("RGBA", shape.size, (155, 56, 0, 0))
        ao.putalpha(shape.point([round(i * 0.34) for i in range(256)]))
        # A soft contact shadow falls only on surfaces under the limb.
        ao.putalpha(
            Image.composite(
                ao.getchannel("A"),
                Image.new("L", shape.size),
                canvas.crop(
                    (off[0], off[1], off[0] + shape.width, off[1] + shape.height)
                ).getchannel("A"),
            )
        )
        canvas.alpha_composite(ao, off)
    canvas.alpha_composite(sprite, at)


def _limb(canvas, joints, bias=0, shadow=False):
    """Smoothly join tapered round sections. Each tuple is x,y,r,X,Y,R."""
    nodes = [j[i : i + 3] for j in joints for i in (0, 3)]
    at, x, y = _window(
        (
            min(a - r for a, b, r in nodes) - 4,
            min(b - r for a, b, r in nodes) - 4,
            max(a + r for a, b, r in nodes) + 4,
            max(b + r for a, b, r in nodes) + 4,
        )
    )
    field = None
    for x1, y1, r1, x2, y2, r2 in joints:
        dx, dy = x2 - x1, y2 - y1
        u = np.clip(((x - x1) * dx + (y - y1) * dy) / max(0.001, dx * dx + dy * dy), 0, 1)
        q = (r1 + (r2 - r1) * u) ** 2 - (x - (x1 + u * dx)) ** 2 - (y - (y1 + u * dy)) ** 2
        if field is None:
            field = q
        else:
            k = 3.8 * min(r1, r2)
            field = np.maximum(field, q) + np.maximum(0, k - np.abs(field - q)) ** 2 / (4 * k)
    z = np.sqrt(np.maximum(0, field))
    _surface(canvas, at, z, field > 0, bias, shadow)


@lru_cache(maxsize=1)
def _shade():
    at, x, y = _window((0, 0, 110, 18))
    a = np.zeros((18 * S, 110 * S, 4), "uint8")
    a[:, :, :3] = (156, 79, 2)
    a[:, :, 3] = (59 * np.exp(-(((x - 55) / 28) ** 2) - ((y - 9) / 3.1) ** 2)).astype("uint8")
    return Image.fromarray(a)


def _body(canvas, cx, top, sy, lean=0, side=False):
    at, x, y = _window((0, 0, W, H))
    if side:
        v = (x - 3) / 0.89
        u = (top - y - 9 * np.exp(-(((v - 25) / 30) ** 2))) / 0.91
    else:
        v = (y - top) / sy
        u = x - cx - lean * np.clip((74 - v) / 45, 0, 1)
    # Continuous contour through the crown, cheeks, middle and rounded base.
    head = 30 * np.sqrt(np.maximum(0, 1 - (v / 32 - 1) ** 2))
    mid = (
        30
        + 1.1 * np.clip((v - 32) / 18, 0, 1)
        + 5 * np.sin(np.clip((v - 49) / 28, 0, 1) * pi / 2) ** 2
    )
    base = 36.1 * np.maximum(0, 1 - np.abs((v - 77) / 26) ** 2.12) ** (1 / 2.12)
    radius = np.where(v <= 32, head, np.where(v <= 77, mid, base))
    q = radius**2 - u**2
    z = np.sqrt(np.maximum(q, 0)) * (1 - 0.155 * np.exp(-(((v - 59) / 11) ** 2)))
    ambient = 0.155 * np.exp(-(((v - 11) / 19) ** 2)) - 0.065 * np.exp(-(((v - 57) / 8) ** 2))
    ambient = (
        ambient + 0.074 * np.exp(-(((v - 79) / 22) ** 2)) - 0.15 * np.exp(-(((v - 104) / 6) ** 2))
    )
    ambient = ambient + 0.036 * np.exp(-(((v - 94) / 6) ** 2)) * np.exp(-((u / 23) ** 2))
    if side:
        ambient = ambient - 0.07
    _surface(canvas, at, z, q > 0, ambient)


def _heart(d, x, y, r):
    _ellipse(d, x - 0.40 * r, y - 0.22 * r, 0.56 * r, 0.57 * r, PINK)
    _ellipse(d, x + 0.40 * r, y - 0.22 * r, 0.56 * r, 0.57 * r, PINK)
    _poly(d, PINK, (x - 0.89 * r, y + 0.05 * r), (x + 0.89 * r, y + 0.05 * r), (x, y + r))
    _ellipse(d, x - 0.49 * r, y - 0.45 * r, 0.21 * r, 0.12 * r, "#FFE7EB")


def _spark(d, x, y, r):
    _poly(
        d,
        "#FF970F",
        (x - r, y),
        (x - 0.3 * r, y - 0.29 * r),
        (x, y - r * 1.28),
        (x + 0.27 * r, y - 0.29 * r),
        (x + r, y),
        (x + 0.28 * r, y + 0.29 * r),
        (x, y + 1.28 * r),
        (x - 0.3 * r, y + 0.29 * r),
    )
    _ellipse(d, x, y, 0.34 * r, 0.34 * r, "#FFFEE4")


def _eye(canvas, x, y, angle, open_y, look, side):
    if open_y <= 0.16:
        d = ImageDraw.Draw(canvas)
        _line(
            d,
            INK,
            1.65,
            *[
                (
                    x + k * cos(angle) - 2 * (k / 6) ** 2 * sin(angle),
                    y + k * sin(angle) + 2 * (k / 6) ** 2 * cos(angle),
                )
                for k in range(-6, 7)
            ],
        )
        return
    at, X, Y = _window((x - 11, y - 11, x + 11, y + 11))
    u = (X - x) * cos(angle) + (Y - y) * sin(angle)
    v = (-(X - x) * sin(angle) + (Y - y) * cos(angle)) / open_y
    rad = np.sqrt((u / 7.55) ** 2 + (v / 8.9) ** 2)
    iris = np.sqrt(((u + 0.3 * side - look) / 5.55) ** 2 + ((v - 1.1) / 6.05) ** 2)
    a = np.empty((*u.shape, 4), dtype="uint8")
    a[:, :, :3] = _ramp(
        rad,
        [
            (0, 255, 252, 207),
            (0.7, 255, 248, 183),
            (0.87, 237, 224, 164),
            (0.937, 158, 107, 45),
            (0.982, 128, 80, 29),
            (1.04, 250, 213, 107),
        ],
    )
    dark = np.clip((1 - iris) * 5, 0, 1)
    pupil = np.clip(4 + 13 * np.exp(-(((v + 3) / 3) ** 2)) + 21 * np.maximum(0, iris - 0.64), 0, 39)
    for i, m in enumerate((1, 0.85, 0.70)):
        a[:, :, i] = (a[:, :, i] * (1 - dark) + dark * pupil * m).astype("uint8")
    a[:, :, :3][((u + 2.12 - look) / 1.15) ** 2 + ((v + 2.45) / 1.05) ** 2 < 1] = (255, 254, 240)
    a[:, :, :3][((u - 2.4 - look) / 0.52) ** 2 + ((v - 2.68) / 0.54) ** 2 < 1] = (237, 224, 183)
    a[:, :, 3] = (rad < 1.045) * 255
    canvas.alpha_composite(Image.fromarray(a), at)


def _face(canvas, cx, cy, angle, pose, f, s, c):
    ca, sa = cos(angle), sin(angle)

    def xy(x, y):
        return cx + ca * x - sa * y, cy + sa * x + ca * y

    def curve(y, w, bend, color, width):
        _line(
            d,
            color,
            width,
            *[xy(i * w / 10, y + bend * (1 - (i / 10) ** 2)) for i in range(-10, 11)],
        )

    d = ImageDraw.Draw(canvas)
    if pose in ("hug", "shy", "joy", "wink", "heart", "done", "dance"):
        for side in (-1, 1):
            x, y = xy(side * 20, 10)
            for i in range(3):
                _line(d, "#FF9662", 1.25, (x - 3 + i * 2, y + 0.7), (x - 2 + i * 2, y - 0.85))
    for side in (-1, 1):
        openness = 1
        if pose == "sleep":
            openness = 0
        elif pose == "blink" or pose == "wink" and side > 0:
            openness = (1, 0.72, 0.24, 0, 0, 0.22, 0.7, 1)[f]
        elif pose in ("hug", "joy", "shy") and f in (2, 3, 4, 5):
            openness = 0
        elif pose == "angry":
            openness = 0.79
        elif pose == "nap":
            openness = 0.9 - 0.11 * s
        ex, ey = xy(17.35 * side, 0)
        _eye(canvas, ex, ey, angle, openness, 1.0 * s if pose == "review" else 0.38 * s, side)
        if pose == "angry":
            _line(d, INK, 2.35, xy(side * 11, -6), xy(side * 23, -11 - 1.1 * s))
        elif pose in ("error", "surprise"):
            _line(d, INK, 1.4, xy(side * 12, -12), xy(side * 18, -14), xy(side * 22, -13))
    if pose in ("talk", "eat", "surprise", "wake", "joy", "play", "dance"):
        r = (3.4 if pose == "surprise" else 4.9) + 0.55 * c
        h = (4.7 if pose == "surprise" else 3.0) + 1.6 * s
        _ellipse(d, *xy(0, 14), r, h, "#803D21")
        _ellipse(d, *xy(0, 14 + 0.53 * h), r * 0.73, h * 0.43, "#FF8E83")
    elif pose == "sleep":
        _ellipse(d, *xy(0, 14), 2 + s * 0.4, 2 + s * 0.4, "#BE6C23")
    elif pose in ("error", "angry"):
        curve(16, 6, -2.6, "#83411D", 1.45)
    else:
        w = 6.4 + 0.55 * s
        curve(13, w, 2.5, "#FFE66C", 1.15)
        curve(12, w, 2.5, "#AC631D", 0.95)


def _bouquet(canvas, x, y, phase):
    d = ImageDraw.Draw(canvas)
    petals = ("#FFFDF0", "#FFD6CC", "#FFF0AA", "#FF9087", "#FFFAF2")
    ends = [
        (-13, -2, 5.5),
        (-6, -11, 6.7),
        (4, -10, 6.6),
        (13, -7, 6.1),
        (14, 3, 6.5),
        (-7, 3, 7.8),
        (4, 4, 8.4),
    ]
    for i, (u, v, r) in enumerate(ends):
        _line(d, "#456A29", 1.65, (x + u, y + v), (x + 6, y + 34), (x + 9 + i * 0.58, y + 42))
    for i in range(17):
        a = i * 2 * pi / 17
        nx, ny = cos(a), sin(a)
        _poly(
            d,
            ("#397740", "#659734", "#739A36")[i % 3],
            (x + 2, y + 17),
            (x + nx * 14 - ny * 3, y + ny * 12 + 5 + nx * 3),
            (x + nx * 22, y + ny * (20 + phase) + 3),
            (x + nx * 14 + ny * 3, y + ny * 12 + 5 - nx * 3),
        )
    for i, (u, v, r) in enumerate(ends):
        a, b = x + u, y + v
        for j in range(8):
            theta = j * pi * 0.25 + phase * 0.24 + i
            px, py = a + cos(theta) * r * 0.61, b + sin(theta) * r * 0.61
            _ellipse(d, px, py + 0.65, r * 0.42, r * 0.42, "#E88355")
            _ellipse(d, px, py, r * 0.42, r * 0.42, petals[(i + 2) % 5])
        _ellipse(d, a, b, r * 0.46, r * 0.44, "#DA670D")
        _ellipse(d, a - 0.25, b - 0.7, r * 0.4, r * 0.38, "#FFA927")
        _ellipse(d, a - 1, b - 1, r * 0.16, r * 0.16, "#FFEA73")
    _line(d, "#F55954", 2.2, (x + 1, y + 32), (x + 11, y + 30))
    _poly(
        d,
        "#DE463C",
        (x - 3, y + 29),
        (x + 6, y + 32),
        (x + 15, y + 26),
        (x + 16, y + 33),
        (x + 6, y + 32),
        (x - 2, y + 36),
    )


def _peace(canvas, x, y, side, a):
    # A thumb over the curled lower fingers and two separately articulated tips.
    def p(u, v):
        return (x + side * (u * cos(a) - v * sin(a)), y + v * cos(a) + u * sin(a))

    _limb(
        canvas,
        [
            (*p(-3.4, 4), 6.5, *p(0, 0), 7.5),
            (*p(-2, -1), 3.1, *p(-5.7, -13.7), 2.47),
            (*p(1, -1), 3.15, *p(5.4, -13.3), 2.5),
            (*p(4, -1), 4.1, *p(6, -4), 3.2),
        ],
        0.013,
        True,
    )
    _limb(canvas, [(*p(-4.5, 1), 2.1, *p(-0.4, -2.4), 2.5)], 0.06, True)


def _foot(canvas, x, y, lean):
    at, px, py = _window((x - 16, y - 26, x + 16, y + 2))
    t = (py - y + 13) / 13
    u = (px - x + lean * (-t + 1) * 0.5) / (9.9 - 0.7 * t)
    q = 1 - np.abs(u) ** 2.7 - np.abs(t) ** 5
    h = 10 * np.maximum(0, q) ** 0.37
    ambient = -0.028 - 0.47 * np.exp(-(((t + 0.06) / 0.47) ** 2))
    _surface(canvas, at, h, q > 0, ambient)


def _rest(canvas, pose, f, s, c):
    # The resting body stretches horizontally, cheek supported by one arm.
    anchor = 88 + 1.0 * s
    _limb(canvas, [(89, 80, 8, 103, 78 + s, 5), (88, 96, 8, 102, 96 + c, 6)], -0.10)
    _body(canvas, 0, anchor, 1, side=True)
    _limb(canvas, [(18, 109, 8, 41, 111, 7), (41, 111, 7, 52, 105 + s, 7)], -0.022, True)
    _limb(canvas, [(59, 66 + s, 4.8, 74, 66 + 2 * c, 4.6)], 0.020, True)
    _face(canvas, 29, 80 + s, -1.07 + 0.06 * c, pose, f, s, c)
    d = ImageDraw.Draw(canvas)
    if pose == "sleep":
        for i in range(2):
            x, y = 38 + i * 14 + s, 37 - 11 * i - c * 2.7
            r = 4 + i * 1.6
            _line(d, "#539DDC", 2.5, (x - r, y - r), (x + r, y - r), (x - r, y + r), (x + r, y + r))
    else:
        _heart(d, 50 + s * 1.4, 36 + c * 1.8, 5.2)


def _arm(canvas, base, end, ball=5.8):
    x, y = base
    u, v = end
    _limb(canvas, [(x, y, 6.7, u, v, ball)], -0.012, True)


def draw(pose, frame, size=(190, 220)):
    """Render one frame. Frame zero of idle is the double peace sign."""
    f = frame % 8
    a = pi * f / 4
    s, c = sin(a), cos(a)
    beat = (1 - c) * 0.5
    im = Image.new("RGBA", (W * S, H * S))
    rest = pose in ("nap", "sleep")
    im.alpha_composite(_shade(), (0, (109 if rest else 111) * S))
    if rest:
        _rest(im, pose, f, s, c)
        return im.resize(size, Image.Resampling.LANCZOS)
    pose = pose if pose != "rest" else "idle"
    flowers = pose in ("heart", "done")
    stretch = pose in ("wake", "stretch")
    jump = pose in ("dance", "joy", "play")
    sy = 1 + (0.007 if pose != "angry" else 0.017) * s
    lift = 5 * beat if jump else 0
    if pose in ("nod", "busy"):
        sy -= 0.057 * beat
    if stretch:
        sy += 0.055 * beat
    if pose == "hug":
        sy -= 0.018 * beat
    cx = 55 + (8.5 if flowers else 0)
    floor_y = 119 - lift
    top = floor_y - 9 - 103 * sy
    lean = 4 * s if jump or pose in ("wave", "tilt") else 0.7 * s
    if pose == "tilt":
        lean += 3
    if pose == "angry":
        lean += 1.6 * sin(2 * a) + 1.4 * c
    angle = 0
    if pose == "tilt":
        angle = 0.21 + 0.23 * s
    if flowers:
        angle = 0.13 + 0.048 * s
    if pose in ("wink", "shy"):
        angle = -0.16 - 0.07 * s
    if pose in ("wave", "dance", "play"):
        angle = 0.12 * s
    if pose == "busy":
        angle = 0.14 * s
    if pose == "review":
        angle = 0.09 * c
    if pose == "hug":
        angle = 0.13 * c
    if pose == "error":
        angle = -0.23 + 0.04 * s
    if pose == "surprise":
        sy += 0.015 * beat
    for side in (-1, 1):
        dx = side * 17
        x = cx + dx
        foot_x = x + (side * 4 * beat if jump else 0)
        foot_y = floor_y - (4 * max(0, s * side) if jump else 0)
        _foot(im, foot_x, foot_y, foot_x - x)
    _body(im, cx, top, sy, lean)
    eyes_x = cx + lean
    eyes_y = top + sy * 32
    if pose == "nod":
        eyes_y += 3.9 * beat
    if pose in ("review", "busy"):
        eyes_y += 4
    if pose == "shy":
        eyes_y += 2
    if flowers:
        eyes_x -= 1.6
    _face(im, eyes_x, eyes_y, angle, pose, f, s, c)
    d = ImageDraw.Draw(im)
    for side in (-1, 1):
        shoulder = (cx + side * 29, top + sy * 55)
        if pose in ("idle", "blink", "tilt", "joy", "wink"):
            x = cx + side * (33.2 + 0.9 * s)
            y = top + 58 + (s * 1.25 if side > 0 else 1.4 * c)
            _peace(im, x, y, side, 0.06 + 0.12 * s * side)
        elif pose in ("wave", "highfive") and side == 1:
            p = (
                (cx + 39 + 4.1 * s, top + 37 + 3 * c)
                if pose == "wave"
                else (cx + 39, top + 45 - 8 * beat)
            )
            _arm(im, shoulder, p)
            r = 7 + 3.5 * beat if pose == "highfive" else 7
            _limb(
                im,
                [
                    (*p, r, p[0] + 2 * s, p[1] - 5, r - 0.6),
                    (p[0] - 3, p[1] - 4, 3, p[0] - r, p[1] - 9, 2.8),
                ],
                0.02,
                True,
            )
            for i in (-1, 1):
                _line(
                    d, "#FF9346", 1.8, (p[0] + i * 7, p[1] - r - 8), (p[0] + i * 9, p[1] - r - 13)
                )
        elif pose in ("dance", "stretch", "surprise", "wake"):
            y = top + (38 - 13 * beat if stretch else 48 + side * 17 * s)
            _arm(im, shoulder, (cx + side * 43, y))
        elif pose in ("shy", "hug", "error", "angry"):
            if pose == "shy":
                p = cx + side * (23 - 2 * s), top + 50 + 2 * c
            elif pose == "hug":
                p = cx + side * (9 + 4 * c), top + 68 + side * 3
            elif pose == "angry":
                p = cx + side * 19, top + 62 - 3 * s
            else:
                p = cx + side * 22, top + 55 + 3 * c
            _arm(im, (cx + side * 30, top + 66), p, 7.1)
        elif pose in ("eat", "play", "busy", "review"):
            _arm(im, shoulder, (cx + side * 18, top + 75 + s * 2), 6.6)
        elif flowers and side == 1:
            _arm(im, shoulder, (cx + 37 + 1.1 * c, top + 73 + 2 * s))
        elif not flowers:
            _arm(im, shoulder, (cx + side * (38 + 1.1 * c), top + 73 + 2 * s))
    if flowers:
        x, y = 23.5 + 0.7 * s, top + 52 - 1.6 * beat
        _bouquet(im, x, y, s)
        _arm(im, (cx - 28, top + 66), (x + 2, y + 23), 7.35)
        if pose == "heart":
            _heart(d, 99, top + 9 + 3 * c, 5.2 + beat)
        else:
            _spark(d, 99, top + 16 + 3 * c, 6 + beat)
            _spark(d, 20, top + 13 - 2 * s, 4)
    elif pose == "hug":
        _heart(d, cx, top + 61, 10 + 3 * beat)
    elif pose == "error":
        _ellipse(d, cx + 33, top + 29 + 6 * beat, 3.8, 5.5, "#81D0F2")
        _ellipse(d, cx + 32, top + 28 + 6 * beat, 1, 1.5, "white")
    elif pose == "wink":
        _heart(d, cx - 36, top + 18 - 8 * beat, 6)
    elif pose in ("eat", "play"):
        y = top + 72 - beat * (14 if pose == "eat" else 9)
        if pose == "eat":
            _ellipse(d, cx, y, 14, 10, "#BE6325")
            _ellipse(d, cx, y - 1, 14, 9, "#FF9B34")
            for i in (-6, 0, 6):
                _line(d, "#FFE690", 2.3, (cx + i - 2, y - 6), (cx + i + 1, y - 2))
        else:
            _ellipse(d, cx, y, 14, 14, "#3184AC")
            _ellipse(d, cx, y - 1, 14, 12, "#64CCDC")
            _ellipse(d, cx - 5, y - 7, 3.8, 2.6, "#D3FEF7")
            _spark(d, cx + 4, y + 1, 6)
    elif pose == "busy":
        y = top + 65 + s * 2
        d.rounded_rectangle(
            _pts([(cx - 18, y), (cx + 18, y + 21)]), round(3 * S), "#D7ECEF", "#405464", max(1, S)
        )
        _line(d, "#405464", 3, (cx - 21, y + 21), (cx + 21, y + 21))
        for j in range(-1, 2):
            _ellipse(d, cx + j * 5, y + 10 + 1.8 * sin(a + j * pi / 2), 1.75, 1.75, "#126C72")
    elif pose == "review":
        y = top + 66 + s * 2
        for side in (-1, 1):
            _poly(
                d,
                "#337985",
                (cx, y),
                (cx + side * 17, y - 4),
                (cx + side * 17, y + 15),
                (cx, y + 19),
            )
            _poly(
                d,
                "#FFF7CF",
                (cx, y + 1),
                (cx + side * 15, y - 2),
                (cx + side * 15, y + 12),
                (cx, y + 15),
            )
            for j in range(3):
                _line(
                    d, "#AC8959", 1, (cx + side * 3, y + 4 + j * 3), (cx + side * 12, y + 2 + j * 3)
                )
    if pose in ("highfive", "dance", "joy", "wake"):
        _spark(d, cx - 38, top + 18 - 5 * beat, 4.3 + beat)
        _spark(d, cx + 35, top + 8 + 3 * beat, 3.2 + beat)
    return im.resize(size, Image.Resampling.LANCZOS)
