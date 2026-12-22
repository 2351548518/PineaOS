"""Android-style recent launches. Store only identifiers in volatile system memory."""

from PIL import Image, ImageDraw
from desktop_ui import _name, _app_icon, _box, _put, _text, _center, _panorama, _theme, PAPER
from navigation import edge, reserved
from registry import _valid_id


LIMIT = 9
SLOTS = 3
PALETTE = (("#264B56", "#A6F5D6"), ("#323E63", "#C0D1FF"), ("#533F52", "#FFD3CD"))


def read(state):
    try:
        file = state / "recents"
        if file.is_symlink() or file.stat().st_size > LIMIT * 256:
            return []
        ids = file.read_text("ascii").splitlines()
        return list(dict.fromkeys(k for k in ids if _valid_id(k)))[:LIMIT]
    except (OSError, ValueError):
        return []


def save(state, ids):
    if not state.is_dir():
        return
    from tempfile import NamedTemporaryFile

    try:
        with NamedTemporaryFile(mode="w", dir=state, encoding="ascii", delete=False) as f:
            f.writelines(k + "\n" for k in ids[:LIMIT] if _valid_id(k))
        import os

        os.replace(f.name, state / "recents")
    except OSError:
        pass


def record(state, key):
    if not _valid_id(key) or not state.is_dir():
        return
    ids = read(state)
    if not ids or ids[0] != key:
        save(state, [key] + [k for k in ids if k != key])


class Overview:
    def __init__(self, ui, index, state, paused):
        self.state, self.index = state, index
        self.paused = paused
        self.ids = [k for k in read(state) if k in index]
        self.page = 0
        self.style = _theme(ui.clock()) if ui.theme is None else ui.theme

    def count(self):
        return max(1, (len(self.ids) + SLOTS - 1) // SLOTS)

    def slot(self, x, y):
        col, offset = divmod(x - 18, 205)
        i = self.page * SLOTS + col
        if 0 <= col < SLOTS and offset < 194 and 122 <= y < 383 and i < len(self.ids):
            return i
        return None

    def draw(self):
        pic = Image.blend(_panorama(self.style), Image.new("RGB", (640, 480), "#0A1F32"), 0.76)
        plane = Image.new("RGBA", (640, 387))
        pc = ImageDraw.Draw(plane)
        d = ImageDraw.Draw(pic)
        _box(pic, (18, 20, 76, 78), "#284A5B", 29)
        _put(pic, "back", 47, 49, PAPER)
        _text(d, 96, 49, "最近使用", 27, PAPER)
        if self.ids:
            _box(pic, (466, 21, 620, 77), "#284A5B", 28)
            _center(d, 543, 49, "清空记录", 18, "#D5F1F8")
        else:
            _center(d, 320, 206, "还没有打开过应用", 25, PAPER)
            _center(d, 320, 257, "打开过的应用会出现在这里", 18, "#C7E4E6")
        for col, key in enumerate(self.ids[3 * self.page : 3 * self.page + 3]):
            tile = self.index[key]
            x = 18 + 205 * col
            bg, accent = PALETTE[col]
            pc.rounded_rectangle((x, 122, x + 193, 382), 28, bg)
            _box(plane, (x + 22, 142, x + 172, 282), accent, 26)
            _app_icon(plane, tile, x + 97, 212, 92)
            _center(pc, x + 97, 313, _name(tile), 21, PAPER, 173)
            _center(
                pc,
                x + 97,
                352,
                "恢复会话" if key == "minicpm_go" and self.paused else "打开",
                16,
                accent,
            )
        sky = pic.crop((0, 122, 640, 387))
        icons = plane.crop((0, 122, 640, 387))
        pic.info.update(wall=sky.tobytes(), icons=icons.tobytes())
        pic.paste(icons, (0, 122), icons)
        n = self.count()
        if n > 1:
            for i in range(n):
                x = 320 - 10 * n + i * 20
                _box(pic, (x, 399, x + 11, 407), PAPER if self.page == i else "#65868F", 4)
        if self.ids:
            hint = (
                "左右翻页    ·    上滑移除记录"
                if n > 1
                else "上滑移除记录    ·    后台任务继续运行"
            )
            _center(d, 320, 435, hint, 17, "#C7E4E6")
        _box(pic, (263, 471, 377, 476), "#C1D1D8", 3)
        return pic

    def release(self, x, y, dx, dy, travel):
        nav = edge(x, y, dx, dy)
        if nav:
            return ("settings" if nav == "settings" else "home", None)
        if travel >= 16 and reserved(x, y):
            return "stay", None
        i = self.slot(x, y)
        if travel < 30:
            if 16 <= x < 80 and 17 <= y < 81:
                return "home", None
            if 466 <= x < 620 and 21 <= y < 77 and self.ids:
                self.ids.clear()
                self.page = 0
                save(self.state, self.ids)
            elif i is not None and i == self.slot(x + dx, y + dy):
                return "open", self.ids[i]
        elif i is not None and -dy >= 69 and abs(dy) > abs(dx) * 1.2:
            self.ids.pop(i)
            self.page = min(self.page, self.count() - 1)
            save(self.state, self.ids)
        elif abs(dx) > 70 and abs(dx) > abs(dy) * 1.2:
            self.page = min(self.count() - 1, max(0, self.page + (1 if dx < 0 else -1)))
        return "stay", None


def browse(host, state, update):
    """Navigation is resolved entirely inside the system process, on release."""
    if host.overlay:
        host.overlay.close()
    if host.buddy:
        host.buddy.leave(background=True)
    model = Overview(host.ui, host.index, state, bool(host.standby.paused))
    origin = (320, 431)
    pic = model.draw()
    host.reveal_page(pic, origin)
    update("overview")
    intent, key = "home", None
    blocked = True
    press = None
    while not host.ending:
        if host.app.need_exit():
            host.app.set_exit_flag(False)
            break
        x, y, down = (
            host.touch.read0() if press and hasattr(host.touch, "read0") else host.touch.read()
        )
        if blocked:
            blocked = bool(down)
        elif down:
            if press is None:
                press = (x, y)
                travel = 0
            end = x, y
            travel = max(travel, abs(x - press[0]) + abs(y - press[1]))
        elif press:
            a, b = press
            press = None
            old = model.page
            intent, key = model.release(a, b, end[0] - a, end[1] - b, travel)
            if intent != "stay":
                break
            if old != model.page:
                to = model.draw()
                step = 1 if old < model.page else -1
                layers = host.motion.planes(pic, to)
                fast = host.prepare(
                    lambda lib: lib.prepare_paging(pic.tobytes(), to.tobytes(), step, layers=layers)
                )
                host.animate(lambda p: host.motion.paging(pic, to, step, p), 0.16, fast)
                pic = to
            else:
                pic = model.draw()
            host.paint(pic)
        if not down:
            host.standby.maintain(False)
            host.activity_tick()
            if host.bar and host.bar.poll():
                host.paint(pic)
        host.wait_desktop(9 if down else 68)
    host.wait_lift = True
    if host.ending:
        return
    from native_return import NEXT

    if NEXT.exists():
        host.ending = True
        return
    if intent == "open" and key in host.index:
        host.ui.settings = False
        host.page = next((i // 8 for i, r in enumerate(host.apps) if r["id"] == key), 0)
        host.home(paint=False)
        host.launch_surface = pic
        host.queued = key
    else:
        host.ui.settings = intent == "settings"
        host.return_page(pic, origin, shade=host.ui.settings)
