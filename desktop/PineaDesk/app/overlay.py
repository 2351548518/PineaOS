"""Optional PineaDesk companion, composited only on the physical display.

No camera, network, or input injection here. The original client frame stays in
Host.buffer. A lens may inspect that frame after a deliberate long press.
"""

from functools import lru_cache
import json
import os
from pathlib import Path
import stat
import time

UI = Path("/var/lib/minicpm-go-ui")
DESKTOP = "pineadesk"
BLOCKED = {"minicpm_go", "settings", "@stock", None, ""}
HOLD = 0.65
NEUTRAL = (0, 0, 0)


def _settings(path):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            return {}
        with path.open("rb") as stream:
            data = json.loads(stream.read(4096))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _number(state, key, default, maximum):
    n = state.get(key)
    return n if type(n) is int and 0 <= n <= maximum else default


def load(directory=UI):
    """Read only an explicit boolean opt-in. A broken file means disabled."""
    state = _settings(directory / "pet.json")
    # "visible" controls the independent chat-page badge in MiniCPM Go.
    if state.get("overlay") is not True:
        return None
    from buddy_cat import get_skin, NAMES

    state["skin"] = get_skin(directory / "pet-skin.json", _number(state, "skin", 0, len(NAMES) - 1))
    return Overlay(state, directory / "overlay-position.json")


def _lens():
    from lens import Lens

    return Lens()


@lru_cache(maxsize=48)
def _sprite(skin, size, crowned, face_left, pose, frame, channels):
    """Generate only opaque horizontal spans. No user pixels enter this cache."""
    from PIL import Image, ImageDraw

    if skin >= 3:
        from buddy_cat import companion

        expression = {"hold": "tilt", "error": "surprise", "joy": "wave"}.get(pose, pose)
        pic = companion(skin, expression, frame, 5 if crowned else 1, (size, size))
        if not face_left:
            pic = pic.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        # The hardware plane accepts opaque run spans only. Do not touch
        # transparent pixels or change the shared cached sprite.
        pic = pic.copy()
        pic.putalpha(pic.getchannel("A").point([0] * 128 + [255] * 128))
        return _spans(pic, size, channels)
    # Match the squirrel, rabbit and cat colourways in MiniCPM Go. Keep the
    # small sprite self-contained so the host never imports a client program.
    light, coat, accent = (
        ("#FFCC78", "#EC8B44", "#187E72"),
        ("#FFFBF0", "#ECE8F3", "#D25479"),
        ("#CCF5D3", "#7AD4AE", "#9761C8"),
    )[skin]
    ink, blush = "#30283D", "#F58386"
    pic = Image.new("RGBA", (32, 32))
    d = ImageDraw.Draw(pic)
    joy = pose == "joy"
    bob = (0, 1, 3, 2, 1, 0)[frame] if joy else int(frame == 1)
    x, y = 13, 17 - bob
    if skin == 0:
        d.rounded_rectangle((18, 9 + frame % 2, 30, 27), 6, coat, ink)
        d.arc((20, 11 + frame % 2, 28, 21), 180, 340, fill=light, width=2)
        d.arc((19, 14, 28, 24), 290, 90, fill="#B45535")
    elif skin == 1:
        d.ellipse((19, 19, 26, 27), light, ink)
    else:
        tail = [(21, 26), (26, 24), (28, 19), (27 + frame % 2, 15)]
        d.line(tail, ink, 5, joint="curve")
        d.line(tail, coat, 3, joint="curve")
    d.rounded_rectangle((6, y - 2, 21, y + 12), 5, coat, ink)
    d.ellipse((9, y + 4, 18, y + 11), "#FFF4D5")
    for sign in (-1, 1):
        a = x + sign * 6
        if skin == 2:
            d.polygon(
                [(a - sign * 4, y - 8), (a + sign * 2, y - 13), (a + sign * 3, y - 4)], coat, ink
            )
        else:
            tip = y - (15 if skin == 1 else 11)
            d.rounded_rectangle((a - 3, tip, a + 3, y - 4), 3, coat, ink)
            d.line((a, tip + 2, a, y - 6), blush, width=2)
        d.rounded_rectangle((a - 2, y + 9, a + 2, y + 12), 2, light, ink)
    d.rounded_rectangle((3, y - 9, 23, y + 4), 5, coat, ink)
    d.ellipse((6, y - 2, 20, y + 3), "#FFF4D5")
    for sign in (-1, 1):
        a = x + sign * 5
        if joy:
            d.line([(a - 1, y - 3), (a, y - 5), (a + 1, y - 3)], ink)
        elif frame == 2 or pose == "rest":
            d.line((a - 1, y - 3, a + 1, y - 3), ink)
        else:
            d.rectangle((a - 1, y - 5, a, y - 3), ink)
            d.point((a, y - 5), "white")
        d.line((a + sign, y - 1, a + 2 * sign, y - 1), blush, 2)
    d.line([(11, y + 1), (13, y), (15, y + 1)], ink)
    d.line((8, y + 5, 19, y + 5), accent, 2)
    d.line((17, y + 5, 18, y + 8), accent, 2)
    if crowned:
        d.polygon(
            [
                (10, y - 8),
                (9, y - 12),
                (12, y - 11),
                (13, y - 14),
                (15, y - 11),
                (17, y - 12),
                (16, y - 8),
            ],
            "#FFD551",
            "#874A24",
        )
    if joy:
        d.polygon([(26, 8), (22, 4), (24, 2), (26, 3), (28, 2), (30, 4)], "#FF6388", ink)
    elif pose == "rest":
        d.line([(24, 3), (28, 3), (24, 7), (28, 7)], "#46619C", 2)
    elif pose == "hold":
        d.ellipse((21, 1, 30, 10), "#FCFFFA", ink)
        d.ellipse((23, 3, 27, 7), "#288677", ink)
        d.line((27, 7, 30, 10), ink, 2)
    elif pose == "error":
        d.ellipse((21, 1, 30, 10), "#D94C60", ink)
        d.line((25, 3, 25, 5), "white", 2)
        d.point((25, 7), "white")
    if not face_left:
        pic = pic.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    pic = pic.resize((size, size), Image.Resampling.NEAREST)
    return _spans(pic, size, channels)


def _spans(pic, size, channels):
    mask = pic.getchannel("A").tobytes()
    raw = pic.convert("RGB").tobytes() if channels == 3 else pic.tobytes()
    spans = []
    for row in range(size):
        start, end = row * size, (row + 1) * size
        while start < end:
            start = mask.find(b"\xff", start, end)
            if start < 0:
                break
            stop = mask.find(b"\0", start, end)
            if stop < 0:
                stop = end
            offset = (row * 640 + start % size) * channels
            spans.append((offset, raw[start * channels : stop * channels]))
            start = stop
    return tuple(spans)


class Overlay:
    """One owner for a contact from first down to lift, even across the dock."""

    desktop = None

    def __init__(self, state, position=None, *, clock=time.monotonic, lens_factory=_lens):
        self.clock = clock
        self.factory = lens_factory
        self.lens = None
        self.position = position
        self.size = (34, 42, 48)[_number(state, "size", 1, 2)]
        from buddy_cat import NAMES

        self.skin = _number(state, "skin", 0, len(NAMES) - 1)
        self.quiet = state.get("quiet") is True
        self.crowned = _number(state, "xp", 0, 10**11) >= 150
        self.rest = _number(state, "rest", 0, 10**11)
        self.until = _number(state, "until", 0, 10**11)
        saved = _settings(position) if position else {}
        self.x = self._edge(saved.get("side") != "left")
        self.y = max(121, min(369, _number(saved, "y", 251, 479)))
        self.target = None
        self.close()

    def _edge(self, right):
        margin = self.size // 2 + 2
        return 640 - margin if right else margin

    def _dock(self, save):
        right = self.x >= 320
        self.x = self._edge(right)
        if right and self.target == DESKTOP:
            # Keep the last column's managed/exclusive markers legible.
            gap = self.size // 2 + 8
            for marker in (143, 280):
                if abs(self.y - marker) < gap:
                    self.y = marker + gap if marker == 143 or self.y >= marker else marker - gap
        if not save or not self.position:
            return
        path = None
        try:
            import tempfile

            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.position.parent, prefix=".pet-", delete=False
            ) as stream:
                path = Path(stream.name)
                json.dump({"side": "right" if right else "left", "y": self.y}, stream)
            os.replace(path, self.position)
        except OSError:
            if path:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    @property
    def active(self):
        return self.lens is not None and self.lens.active

    @property
    def busy(self):
        return self.contact is not None or self.active or self.lift

    def close(self):
        if self.lens is not None:
            self.lens.close()
        self.target = None
        self.contact = None
        self.physical_down = False
        self.pass_through = self.dragging = self.lift = False
        self.dirty = False
        self.last_pose = None
        self.reaction = ""
        self.react_until = 0
        self._dock(False)

    def enter(self, app_id):
        app_id = None if app_id in BLOCKED else app_id
        if self.target != app_id:
            self.close()
            self.target = app_id
            self._dock(False)

    def _pose(self):
        now = self.clock()
        if self.contact and not self.dragging and now - self.contact[4] >= HOLD:
            return "hold", 0
        if now < self.react_until:
            return self.reaction, min(5, int((self.react_until - now) * 6))
        if self.rest and time.time() < self.rest:
            return "rest", 0
        if self.quiet:
            return "idle", 0
        tick = now % 4.8
        return "idle", 2 if tick < 0.18 else int(0.65 <= tick < 1.3)

    def _hidden(self):
        if self.until and self.until <= time.time():
            self.until = 0
        return not self.target or bool(self.until)

    def poll(self):
        if self._hidden():
            return False
        if self.active:
            changed = self.lens.poll()
            if self.active:
                return changed or self.dirty
            self.dirty = True
            self.lift = self.physical_down
        return self.dirty or self.last_pose != self._pose()

    def layers(self, op, data):
        """Return unmodified application pixels and reusable artwork separately."""
        if self._hidden():
            return op, data, None
        if self.active:
            self.dirty = False
            shown, pixels = self.lens.present(op, data)
            return shown, pixels, None
        channels = 3 if op == b"R" else 4 if op == b"Q" else 0
        if not channels or len(data) != 640 * 480 * channels:
            return op, data, None
        self.last_pose = self._pose()
        self.dirty = False
        spans = _sprite(
            self.skin, self.size, self.crowned, self.x >= 320, *self.last_pose, channels
        )
        start = ((self.y - self.size // 2) * 640 + self.x - self.size // 2) * channels
        return op, data, (start, spans)

    def present(self, op, data):
        """Single-layer compatibility API for callers without a desktop host."""
        op, data, pet = self.layers(op, data)
        if pet is None:
            return op, data
        from system_bar import compose

        return op, compose(op, data, pet=pet)

    def _press(self, op, data):
        if self.target in BLOCKED:
            return
        try:
            if self.lens is None:
                self.lens = self.factory()
            self.lens.desktop = self.desktop if self.target == DESKTOP else None
            self.lens.start(self.target, op, data)
        except (ImportError, OSError, ValueError, RuntimeError, AttributeError):
            if self.lens is not None:
                self.lens.close()
            self.reaction, self.react_until = "error", self.clock() + 1.2

    def touch(self, x, y, down, op, data):
        """The lens receives only fresh contacts. Return its approved event verbatim."""
        self.physical_down = bool(down)
        if self._hidden():
            self.pass_through = bool(down)
            return x, y, down
        if self.active:
            result = self.lens.touch(x, y, down)
            if not self.active:
                self.dirty = True
                self.lift = bool(down)
            return result
        if self.lift:
            self.lift = bool(down)
            return NEUTRAL
        if self.pass_through:
            self.pass_through = bool(down)
            return x, y, down
        now = self.clock()
        if not self.contact:
            if not down:
                return x, y, down
            if (x - self.x) ** 2 + (y - self.y) ** 2 > (self.size // 2 + 2) ** 2:
                self.pass_through = True
                return x, y, down
            self.contact = x, y, self.x, self.y, now
            self.dragging = False
            self.dirty = True
            return NEUTRAL
        px, py, home_x, home_y, start = self.contact
        if down:
            dx, dy = x - px, y - py
            if self.dragging or dx * dx + dy * dy >= 9 * 9:
                self.dragging = True
                old = self.x, self.y
                self.x = max(self._edge(False), min(self._edge(True), home_x + dx))
                self.y = max(121, min(369, home_y + dy))
                self.dirty |= old != (self.x, self.y)
            return NEUTRAL
        self.contact = None
        self.dirty = True
        if self.dragging:
            self._dock(True)
        elif now - start >= HOLD:
            self._press(op, data)
        elif not self.quiet:
            self.reaction, self.react_until = "joy", now + 0.95
        self.dragging = False
        return NEUTRAL
