"""Bake Yuexin's eight-frame actions from the companion's articulated outlines.

All drawing is offline. Coordinates are in a 69-unit-wide figure space; every
joint is positioned before rasterizing, including the paws, ears and forked tail.
"""

from math import cos, sin, pi, radians
from PIL import Image, ImageDraw

INK = "#623B31"
COAT = "#D6BA98"
SHADE = "#C8A682"
FUR = "#FFFEFC"
BLUE = "#436FAB"
ROSE = "#F47C82"
PINK = "#F9BBAC"

_STEPS = [
    ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * t * t * (1 - t), t**3)
    for t in (i / 10 for i in range(1, 11))
]
_RING = [(cos(i * pi / 20), sin(i * pi / 20)) for i in range(40)]


def _joint(x, y, angle=0, sx=1, sy=1):
    c, s = cos(radians(angle)), sin(radians(angle))
    return lambda a, b: (x + a * c * sx - b * s * sy, y + a * s * sx + b * c * sy)


def _path(start, *rest):
    x, y = start
    pts = [start]
    for seg in rest:
        if len(seg) == 2:
            pts.append(seg)
            x, y = seg
        else:
            a, b, c, d, e, f = seg
            pts.extend(
                (i * x + j * a + k * c + l * e, i * y + j * b + k * d + l * f)
                for i, j, k, l in _STEPS
            )
            x, y = e, f
    return pts


def _map(joint, pts):
    return [joint(*pt) for pt in pts]


class _Canvas:
    S = 8

    def __init__(self):
        self.im = Image.new("RGBA", (69 * self.S, 80 * self.S))
        self.pen = ImageDraw.Draw(self.im)
        self.ox, self.oy = 36, 9
        self.zoom = 1

    def coords(self, pts):
        return [
            (round(self.S * (self.ox + self.zoom * x)), round(self.S * (self.oy + self.zoom * y)))
            for x, y in pts
        ]

    def fill(self, pts, col):
        self.pen.polygon(self.coords(pts), fill=col)

    def line(self, pts, col=INK, width=2.25):
        xy = self.coords(pts)
        w = max(1, round(self.S * self.zoom * width))
        self.pen.line(xy, col, w, joint="curve")
        r = (w - 1) / 2
        for x, y in (xy[0], xy[-1]):
            self.pen.ellipse((x - r, y - r, x + r, y + r), fill=col)

    def shape(self, pts, col, edge=INK, width=2.25):
        self.fill(pts, col)
        if edge:
            self.line(pts + [pts[0]], edge, width)

    def dot(self, x, y, w, h, col, edge=None, width=1.5):
        self.shape([(x + w * a, y + h * b) for a, b in _RING], col, edge, width)

    def shine(self, x, y, r):
        self.shape(
            [
                (x + r * a, y + r * b)
                for a, b in (
                    (0, -1),
                    (0.3, -0.28),
                    (0.87, 0),
                    (0.3, 0.28),
                    (0, 1),
                    (-0.27, 0.28),
                    (-0.87, 0),
                    (-0.27, -0.28),
                )
            ],
            "#FFDE79",
            "#C3883C",
            0.85,
        )

    def heart(self, x, y, r):
        self.shape(
            _map(
                _joint(x, y, 0, r, r),
                _path((0, 1), (-2, -0.35, -0.73, -1.66, 0, -0.72), (0.73, -1.66, 2, -0.35, 0, 1)),
            ),
            "#FA828B",
            "#BD4E52",
            1.2,
        )
        self.dot(x - 0.5 * r, y - 0.51 * r, 0.15 * r, 0.17 * r, "#FFF5E6")


def _tail(p, joint, phase):
    """Separate two pointed locks of fur keep the tail legible at icon size."""
    tip = sin(phase)
    pts = _path(
        (-14, 51),
        (-19, 55, -24, 51, -28, 46 - 4 * tip),
        (-28, 49 - 3 * tip),
        (-25, 53 - 2 * tip),
        (-33, 51 - 2 * tip),
        (-31, 54),
        (-27, 57, -19, 61, -13, 58),
    )
    p.shape(_map(joint, pts), COAT, INK, 2.1)


def _face(p, head, pose, f, phase, closed=False):
    def line(col, w, *args):
        p.line(_map(head, _path(*args)), col, w)

    def mark(x, y, w, h, col):
        p.fill([head(x + w * a, y + h * b) for a, b in _RING], col)

    def shape(col, *args):
        p.fill(_map(head, _path(*args)), col)

    happy = pose in ("joy", "done", "highfive", "dance", "play", "wake")
    shy = pose in ("hug", "shy", "heart")
    dx = -3.4 + (0.7 * sin(phase) if pose in ("tilt", "review", "talk") else 0)
    y = 19.3
    wink = pose == "wink" and 1 <= f <= 6
    for side in (-1, 1):
        a = dx + side * (
            10.25
            if closed or happy or shy or wink or pose in ("blink", "nod", "eat", "angry")
            else 8.7
        )
        if happy or shy or wink or pose in ("angry", "eat", "surprise"):
            mark(a + side * 2.7, y + 5.75, 3.4, 1.55, PINK)
        if pose == "angry":
            line(
                BLUE,
                3.35,
                (a + side * 2, y - 3.35),
                (a - side * 1.1, y + 0.1),
                (a - side * 1.1, y + 3.15),
            )
        elif (
            closed
            or pose in ("sleep", "nap", "nod", "eat")
            and (pose in ("sleep", "nap") or 2 <= f <= 5)
        ):
            line(
                BLUE,
                2.55,
                (a - 2.8, y + 0.8),
                (a - 1.6, y + 2.7, a + 1.6, y + 2.7, a + 2.8, y + 0.8),
            )
        elif pose == "blink":
            high = (3.7, 2.4, 0.55, 0, 0, 0.55, 2.5, 3.7)[f]
            span = (3.7 - high) * 0.67
            line(BLUE, 3.2, (a - span, y - high + 0.4), (a + span, y + high + 0.4))
        elif wink and side < 0 or happy:
            line(BLUE, 3, (a + side * 2.2, y - 3.6), (a - side * 1.9, y), (a + side * 2.2, y + 3.6))
        elif shy and 1 <= f <= 6:
            line(BLUE, 2.65, (a - 3.4, y + 1), (a - 1.7, y - 2, a + 1.7, y - 2, a + 3.4, y + 1))
        elif pose == "error":
            line(BLUE, 2.8, (a - 2.7, y - 2.7), (a + 2.7, y + 2.7))
            line(BLUE, 2.8, (a + 2.7, y - 2.7), (a - 2.7, y + 2.7))
        elif pose == "surprise":
            mark(a, y, 2.6, 5, BLUE)
            mark(a - 0.45, y - 2, 1, 1.35, "#FFFDF8")
        else:
            line(BLUE, 3.65, (a, y - 3.45), (a, y + 3.45))
    if pose == "surprise":
        mark(dx, y + 3.25, 2.2, 2.9, INK)
        mark(dx, y + 4.4, 1.3, 1.1, ROSE)
    else:
        if happy or pose == "talk" and f not in (0, 3, 6):
            shape(
                ROSE,
                (dx - 3.85, y + 2.1),
                (dx - 2.6, y + 10 + sin(phase), dx + 2.6, y + 10 + sin(phase), dx + 3.85, y + 2.1),
            )
        line(
            INK,
            2.2,
            (dx - 4.1, y + 1.2),
            (dx - 3.1, y + 2.8, dx - 1.4, y + 2.8, dx, y + 1.15),
            (dx + 1.45, y + 2.75, dx + 3.15, y + 2.75, dx + 4.25, y + 1.15),
        )


def _head_outline(ear):
    side = _path(
        (-16, 33.6),
        (-20.9, 31.5),
        (-23.1, 34.1),
        (-22.7, 29.7),
        (-27.4, 32),
        (-24.7, 24),
        (-28.4, 22.3),
        (-22.3, 14.6, -22.7, 14.7, -19, 9.6),
        (-18.5, 6.2, -19.1, -0.8 + ear, -16.1, 1 + ear),
        (-13.2, 2.7 + ear, -10.9, 4.3, -8.3, 6.3),
    )
    return side + [(8.3, 6.3)] + [(-x, y) for x, y in reversed(side[:-1])]


def _paw(p, x, y, tx, ty, width=8.8, bend=0, beans=False):
    # Upper arm and rounded mitten make a single contour, open at the shoulder.
    dx, dy = tx - x, ty - y
    length = max(1.0, (dx * dx + dy * dy) ** 0.5)
    r = width / 2

    def point(u, v):
        return x + (u * dx - v * dy) / length, y + (u * dy + v * dx) / length

    pts = _path(
        (0, r),
        (0.25 * length, r + bend, 0.78 * length, r + bend, length, r),
        (length + r * 1.31, r, length + r * 1.31, -r, length, -r),
        (0.78 * length, -r + bend, 0.25 * length, -r + bend, 0, -r),
    )
    arm = _map(point, pts)
    p.fill(arm, FUR)
    p.line(arm, width=2.12)
    if beans:
        p.dot(tx, ty + 0.5, 1.95, 1.55, ROSE)
        for j in (-1, 0, 1):
            p.dot(tx + j * 2.25, ty - 2.3 + abs(j) * 0.65, 0.86, 0.87, PINK)


def _recline(p, pose, phase):
    """A curled sleeper and a spread-out midday nap have different silhouettes."""
    s = sin(phase)
    p.ox = 34.5
    p.oy = 24.0
    p.zoom = 0.9
    p.dot(0, 39, 32, 2.25, (96, 62, 42, 36))
    p.shape(_path((4, 12), (27, 4, 37, 15, 33, 29), (28, 25), (29, 28), (21, 23), (9, 20)), COAT)
    if pose == "nap":
        p.shape(
            _path(
                (-25, 28),
                (-22, 12 + s, 5, -3 + s, 21, 14 + s),
                (27, 17, 33, 32, 27, 35),
                (21, 39, 13, 35, 8, 35),
                (2, 35, -19, 41, -25, 28),
            ),
            COAT,
        )
        p.shape(
            _path(
                (-25, 31),
                (-28, 39, -20, 45, -12, 34),
                (-6, 35, -2, 33, 1, 34),
                (3, 41, 12, 41, 14, 34),
                (21, 35, 25, 32, 25, 28),
                (13, 15, -10, 22, -25, 31),
            ),
            FUR,
        )
        h = _joint(-3.5, 3 + s, -9, 1, 0.84)
        pts = _map(h, _head_outline(0.3 * s))
        p.fill(pts, COAT)
        p.line(pts)
        p.fill(
            _map(
                h,
                _path(
                    (-19, 36),
                    (-14, 22, -12, 11, -6, 11),
                    (-1, 11, 1, 24, 21, 30),
                    (9, 36),
                    (-12, 38),
                ),
            ),
            FUR,
        )
        _face(p, h, pose, 0, phase, True)
        p.line(_map(h, _path((3, 28), (10, 25, 18, 31, 9, 35))), width=2)
    else:
        p.shape(
            _path(
                (-21, 19),
                (-14, -2 + s, 22, -2 + s, 24, 25),
                (27, 36, 14, 40, -1, 37),
                (-11, 39, -24, 37, -21, 19),
            ),
            FUR,
        )
        h = _joint(-4.4, -3 + s, 6, 0.88, 0.85)
        pts = _map(h, _head_outline(0.48 * s))
        p.fill(pts, COAT)
        p.line(pts)
        p.fill(
            _map(
                h,
                _path(
                    (-16, 35),
                    (-15, 22, -10, 10, -6, 10),
                    (-1, 10, 3, 19, 16, 32),
                    (5, 34),
                    (-10, 36),
                ),
            ),
            FUR,
        )
        _face(p, h, pose, 0, phase, True)
        p.shape(
            _path(
                (22, 24),
                (39, 23, 34, 39, 11, 38),
                (-2, 35),
                (-10, 38),
                (-6, 33),
                (-13, 31),
                (2, 29, 23, 35, 22, 24),
            ),
            COAT,
        )
        _paw(p, -13, 25, -16, 30, 8)
        _paw(p, 1, 26, -1, 30, 8)
    for i in range(2):
        x = 19 + i * 9
        y = -1 - 7 * i - 2 * sin(phase + i)
        p.line([(x - 2, y), (x + 1.8, y), (x - 2, y + 5), (x + 2.5, y + 5)], BLUE, 1.7)


def _fish(p, x, y, angle):
    j = _joint(x, y, angle)
    p.shape(
        _map(
            j,
            _path(
                (-11, -0.6),
                (-9, -6, -1, -7, 6, -1.7),
                (10, -4.7),
                (10, 4.7),
                (6, 1.7),
                (-1, 7, -9, 5, -11, -0.6),
            ),
        ),
        "#A1D7DD",
        INK,
        1.65,
    )
    p.dot(*j(-7, -1), 1, 1, INK)
    p.line(_map(j, _path((-3, -3), (-1, -1, -1, 1, -3, 3))), INK, 1.25)


def _stand(p, pose, f, phase):
    sw = sin(phase)
    up = 0.5 - 0.5 * cos(phase)
    bounce = 1.9 * up
    head_angle = 0
    head_x = 0
    lift = 0
    tilt = 0
    arms = "default"
    scale = 1
    if pose == "tilt":
        head_angle = 16 * up
        head_x = 1.8 * up
    elif pose == "angry":
        head_x = 1.2 * sin(phase * 3)
        bounce = 3 * up
        arms = "fists"
    elif pose == "nod":
        bounce = 5 * up
        scale = 1 - 0.09 * up
    elif pose == "wink":
        head_angle = -11 * up
        arms = "fists"
    elif pose in ("wave", "highfive"):
        arms = pose
        head_angle = -8 * up
        head_x = -1.5 * up
    elif pose in ("hug", "heart", "shy", "eat", "busy", "review"):
        arms = pose
        head_angle = sw * (6 if pose == "review" else 3)
    elif pose in ("stretch", "wake"):
        lift = 1.5 * up
        bounce = -6 * up
        p.zoom = 0.90
        p.oy = 13
        arms = "stretch"
    elif pose in ("surprise", "error"):
        lift = 4.7 * up
        arms = "fists"
    elif pose in ("joy", "dance", "done", "play"):
        p.zoom = 0.90
        p.ox = 35.5
        p.oy = 13
        lift = (10 if pose == "joy" else 7) * up
        head_angle = 8 * sw
        arms = pose
        tilt = sw * 4
    elif pose == "talk":
        bounce = sw * 0.95

    p.dot(-1, 64, 18 - 5 * up if lift else 18, 1.75, (78, 50, 30, 32))
    base = 63 - lift
    shift = -lift + bounce
    head = _joint(head_x + tilt, 17 + shift, head_angle, 1, scale)

    def h(x, y):
        return head(x, y - 17)

    tail = _joint(0, -lift, 0, 0.97, 1)
    _tail(p, tail, phase)
    # The white belly and head are a continuous shape; there is no chin seam.
    outline = _map(h, _head_outline(0.65 * sw))
    x, y = outline[-1]
    kick = sw * 3 if pose in ("dance", "play", "joy") else 0
    edge = _path(
        (x, y),
        (20 + tilt * 0.7, 43 + shift, 17, 52 - lift, 18 + kick * 0.5, base - 6),
        (18 + kick, base + 1.5 + kick, 16, base + 2 + kick, 10, base - 1.5),
        (-11, base - 1.5),
        (-15, base + 3 - kick, -20 - kick, base + 2 - kick, -18 - kick * 0.5, base - 6),
        (-18, base - 15, -18 + tilt * 0.5, 42 + shift, *outline[0]),
    )
    p.fill(outline + edge, FUR)
    blaze = _path(
        (16, 33.6),
        (11, 30, 8, 23, 4.8, 19),
        (2, 16, 1.8, 10, -5.3, 10),
        (-11, 10, -11.7, 19, -13.6, 22),
        (-15.7, 26, -16, 30, -16, 33.6),
    )
    p.fill(outline + _map(h, blaze), COAT)
    p.line(outline + edge, width=2.35)
    _face(p, h, pose, f, phase)
    if pose == "angry":
        for side in (-1, 1):
            p.line(_map(h, [(side * 15, 9), (side * 14, 12), (side * 17, 13)]), "#CD6255", 1.9)
    elif pose in ("surprise", "error"):
        p.line(_map(h, [(27, -1), (25, 5)]), "#D86642", 3.4)
        p.dot(*h(24.4, 8.6), 1.7, 1.7, "#D86642")
    elif pose in ("wink", "done", "wake"):
        p.shine(*h(-25, 1 + 2 * sw), 4.6)
        if pose != "wink":
            p.shine(*h(23, 4 - 2 * sw), 3.8)

    def paw(x, y, u, v, w=8.8, b=0, beans=False):
        _paw(p, x + tilt * 0.52, y + shift, u + tilt * 0.58, v + shift, w, b, beans)

    def curled(d):
        if d == -1:
            paw(-14, 40, -19.6, 36, 8.15, -1.1)
        else:
            paw(12.45 if pose == "tilt" else 13.4, 40, 16, 33, 8, 0.7)

    if arms == "default":
        curled(-1)
        curled(1)
    elif arms == "stretch":
        for d in (-1, 1):
            paw(12.7 * d, 39, (20 - 6 * up) * d, 21 - 9 * up, 8.4, d * 9)
    elif arms == "wave":
        curled(-1)
        paw(12.6, 39, 22 + 3.3 * sin(2 * phase), 24 - 3 * up, 9.4, 1.5, True)
    elif arms == "highfive":
        curled(-1)
        paw(10, 41, 16 + sw, 36 - 3 * up, 12 + 5 * up, 1.4, True)
    elif arms == "fists":
        paw(-12.5, 42, -17, 35 - 2 * up, 10)
        paw(12.5, 42, 15, 35 - 2 * up, 10)
    elif arms == "shy":
        for d in (-1, 1):
            paw(12 * d, 39, (14 - 4 * up) * d, 31 - 2 * up, 9.8, d * 2)
    elif arms == "hug":
        for d in (-1, 1):
            paw(15 * d, 39, (12 - 8 * up) * d, 42 + d * 2, 9, d * 1.8)
    elif arms == "heart":
        p.heart(0, 40, 9 + 2.6 * up)
        for d in (-1, 1):
            paw(16 * d, 41, (10 - 2 * up) * d, 45, 8)
    elif arms in ("joy", "dance", "done", "play"):
        if arms == "play":
            _fish(p, -2 + 12 * sw, 59, -sw * 22)
        for d in (-1, 1):
            if arms == "dance":
                paw(13 * d, 38, 25 * d, 31 + sw * d * 8, 8.4, -d * 3)
            if arms == "done":
                paw(12 * d, 39, 20 * d, 26, 9, d, True)
            if arms == "joy":
                paw(14 * d, 38, 21 * d, 45 - 4 * up, 7.5, d * 1.3)
            if arms == "play":
                paw(14 * d, 39, 10 * d + sw * 4, 48 + sw * d * 4, 9)
    elif arms == "eat":
        _fish(p, -2, 35 - up * 4, -5 - 5 * sw)
        for d in (-1, 1):
            paw(15 * d, 40, (10 - up) * d, 37 - up * 3, 8.8, d)
    elif arms == "busy":
        p.shape(_path((-14, 49), (13, 49), (17, 57), (-17, 57)), "#90C6DF", INK, 1.8)
        for d in range(-2, 3):
            p.line([(d * 5 - 1, 53), (d * 5 + 1, 53)], FUR, 1.6)
        for d in (-1, 1):
            paw(14 * d, 39, 9 * d, 43 + d * 3 * sin(phase * 2), 8.5)
    elif arms == "review":
        x, y = h(8.5, 20)
        p.line([(x, y), (x + 10, y + 16)], INK, 4.1)
        p.dot(x, y, 8, 8, "#D8F2FF", INK, 2.35)
        p.line([(x, y - 4), (x, y + 4)], BLUE, 4.4)
        p.dot(x - 4, y - 3, 1, 1, FUR)
        paw(12.4, 41, 16, 34, 9)
        curled(-1)
    if pose == "hug":
        p.heart(23, 4 - 2 * up, 5)
    if pose == "heart":
        p.heart(-24, 5 - 4 * up, 3.1)


def draw(pose, frame, size=(190, 220)):
    """Render one transparent, uncached frame for the offline sprite pack."""
    f = frame % 8
    phase = f * pi / 4
    p = _Canvas()
    if pose in ("nap", "sleep", "rest"):
        _recline(p, "sleep" if pose == "rest" else pose, phase)
    else:
        _stand(p, pose, f, phase)
    return p.im.resize(size, Image.Resampling.LANCZOS)
