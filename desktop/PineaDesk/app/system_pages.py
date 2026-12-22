"""Local Settings and Pictures surfaces. No child display, network, capture or storage writes."""

from pathlib import Path
import os
import stat
import time

from PIL import Image, ImageDraw, ImageOps
from desktop_ui import INK, PAPER, _box, _center, _gradient, _put, _rounded, _text
from navigation import edge, reserved

MEDIA = Path("/maixapp/share/picture")
CARD = "#204556"
DIM = "#BAD5DE"
MINT = "#B3F8DF"
PAGE = 6


def backdrop(title, action):
    canvas = _gradient(640, 480, "#0E3143", "#115058", "#102A40", "#0E283A")
    draw = ImageDraw.Draw(canvas)
    _box(canvas, (18, 23, 76, 79), "#24495B", 27)
    _put(canvas, "back", 47, 51, PAPER)
    _text(draw, 95, 50, title, 26, PAPER, 324)
    _box(canvas, (447, 23, 622, 79), CARD, 26)
    _center(draw, 534, 51, action, 18, PAPER, 162)
    _box(canvas, (263, 471, 377, 476), "#C1D1D8", 3)
    return canvas, draw


def metrics(host):
    data = host.stats()
    try:
        disk = os.statvfs("/maixapp")
        data.update(
            free=disk.f_bavail * disk.f_frsize / 2**30, size=disk.f_blocks * disk.f_frsize / 2**30
        )
    except (OSError, AttributeError):
        pass
    try:
        minutes = int(float(Path("/proc/uptime").read_text().split()[0])) // 60
        data["uptime"] = f"{minutes // 60} 时 {minutes % 60} 分"
    except (OSError, IndexError, ValueError, OverflowError):
        pass
    return data


class Settings:
    """System information and direct links to the system controls."""

    def __init__(self, host):
        self.host = host
        self.deadline = 0

    def draw(self):
        m = metrics(self.host)
        self.deadline = time.monotonic() + 5
        im, d = backdrop("系统设置", "返回桌面  ›")

        def meter(x, title, free, total, units, accent):
            _box(im, (x, 98, x + 296, 226), CARD, 22)
            _text(d, x + 20, 123, title, 17, DIM)
            if free is None or not total:
                _text(d, x + 20, 168, "暂不可用", 21, PAPER)
                return
            ratio = max(0, min(1, free / total))
            _text(
                d,
                x + 20,
                162,
                f"{free:g} {units}" if units == "MiB" else f"{free:.1f} {units}",
                26,
                PAPER,
                172,
                strong=True,
            )
            _text(
                d,
                x + 276,
                165,
                f"共 {total:g}" if units == "MiB" else f"共 {total:.1f}",
                16,
                DIM,
                95,
                "rm",
            )
            _box(im, (x + 20, 195, x + 276, 202), "#3B5F70", 3)
            if ratio > 0:
                _box(im, (x + 20, 195, x + 20 + max(7, round(256 * ratio)), 202), accent, 3)

        meter(18, "可用内存", m.get("available"), m.get("total"), "MiB", "#79E6C1")
        meter(326, "剩余存储", m.get("free"), m.get("size"), "GiB", "#8FC8FF")
        _box(im, (18, 239, 622, 330), CARD, 22)
        temp = m.get("celsius")
        ghz = m.get("ghz")
        for i, (key, value) in enumerate(
            (
                ("开机时长", m.get("uptime", "—")),
                ("CPU 频率", f"{ghz:.2f} GHz" if ghz is not None else "—"),
                ("芯片温度", f"{temp:.1f} °C" if temp is not None else "—"),
            )
        ):
            x = 120 + i * 200
            _center(d, x, 263, key, 16, DIM)
            warn = i == 2 and (temp or 0) >= 72
            _center(d, x, 300, value, 21, "#FFBC7A" if warn else PAPER, 187)
            if i < 2:
                d.line((x + 100, 260, x + 100, 305), fill="#406170")
        _box(im, (18, 344, 622, 416), MINT, 24)
        _text(d, 40, 380, "桌面控制中心", 22, INK)
        _text(d, 559, 381, "壁纸  ·  快速启动", 17, "#275B57", 230, "rm")
        _put(im, "next", 591, 380, INK)
        _center(d, 320, 443, "每 5 秒刷新    ·    当前为基础设置", 16, DIM)
        return im

    def release(self, x, y, dx, dy, travel):
        if travel >= 35:
            return
        if 18 <= x < 622 and 344 <= y < 416:
            return "settings"

    def back(self):
        return "home"


def _identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def photos(root):
    """Find still images beneath the known library. Never traverse links or hidden folders."""
    pending = [root]
    images = []
    visited = 0
    while pending and visited < 4096:
        folder = pending.pop()
        try:
            if folder.resolve() != folder:
                continue
            with os.scandir(folder) as it:
                for entry in it:
                    visited += 1
                    if visited > 4096:
                        break
                    if entry.name.startswith("."):
                        continue
                    path = Path(entry.path)
                    if entry.is_dir(follow_symlinks=False):
                        if len(path.parts) - len(root.parts) <= 3:
                            pending.append(path)
                    elif path.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp"):
                        st = path.lstat()
                        if (
                            stat.S_ISREG(st.st_mode)
                            and st.st_nlink == 1
                            and 0 < st.st_size <= 16 * 2**20
                        ):
                            images.append((path, _identity(st)))
        except (OSError, RuntimeError):
            continue
    images.sort(key=lambda item: item[1][3], reverse=True)
    return images, visited >= 4096


def decode(item, bounds):
    """Decode through a verified local file descriptor and bound peak pixel memory."""
    path, stamp = item
    try:
        if path.resolve() != path:
            return None
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as fp:
            st = os.fstat(fp.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stamp != _identity(st):
                return None
            if os.name == "posix" and os.readlink(f"/proc/self/fd/{fp.fileno()}") != str(path):
                return None
            with Image.open(fp, formats=["JPEG", "PNG", "BMP"]) as im:
                if im.width * im.height > 24_000_000 or max(im.size) > 10000 or min(im.size) < 2:
                    return None
                if max(im.size) > 100 * min(im.size):
                    return None
                im.draft("RGB", bounds)
                if im.width * im.height > 4_600_000:
                    return None
                im.thumbnail(bounds, Image.Resampling.BILINEAR)
                return ImageOps.exif_transpose(im).convert("RGB")
    except (
        OSError,
        RuntimeError,
        ValueError,
        OverflowError,
        SyntaxError,
        Image.DecompressionBombError,
        MemoryError,
        IndexError,
        KeyError,
        TypeError,
    ):
        return None


class Gallery:
    """Load only the visible thumbnails. Release all artwork on leaving this page."""

    def __init__(self, root=MEDIA):
        self.items, self.limited = photos(root)
        self.page = 0
        self.index = None
        self.zoom = False
        self.detail = None
        self.thumbs = {}
        self.pending = []
        self.deadline = float("inf")
        self.load()

    def load(self):
        self.detail = None
        self.zoom = False
        start = self.page * PAGE
        self.pending = list(range(start, min(start + PAGE, len(self.items))))
        self.thumbs.clear()

    def advance(self):
        if self.index is None and self.pending:
            i = self.pending.pop(0)
            self.thumbs[i] = decode(self.items[i], (282, 190))
            return True
        return False

    def draw(self):
        if self.index is not None:
            return self.picture()
        count = len(self.items)
        title = "相册" if not count else f"相册   {count}{'+' if self.limited else ''} 张"
        im, d = backdrop(title, "返回桌面  ›")
        if not count:
            _box(im, (18, 101, 622, 380), CARD, 24)
            d.rounded_rectangle((281, 146, 359, 207), radius=12, outline=MINT, width=4)
            d.ellipse((295, 158, 306, 169), fill=MINT)
            d.line([(285, 196), (307, 176), (317, 186), (335, 168), (355, 189)], fill=MINT, width=4)
            _center(d, 320, 251, "没有可预览的照片", 24, PAPER)
            _center(d, 320, 292, "基础相册只显示本地照片", 17, DIM)
        else:
            for slot in range(min(count - self.page * PAGE, PAGE)):
                x, y = 18 + 204 * (slot % 3), 94 + 149 * (slot // 3)
                i = self.page * PAGE + slot
                img = self.thumbs.get(i)
                if img is None:
                    _box(im, (x, y, x + 194, y + 137), CARD, 18)
                    _center(
                        d, x + 97, y + 68, "载入中" if i in self.pending else "无法预览", 18, DIM
                    )
                else:
                    tile = ImageOps.fit(img, (194, 137), Image.Resampling.BILINEAR)
                    im.paste(tile, (x, y), _rounded(194, 137, 18))
        multi = count > PAGE
        if multi:
            for x, icon, active in [
                (20, "back", self.page > 0),
                (520, "next", (self.page + 1) * PAGE < count),
            ]:
                _box(im, (x, 397, x + 100, 456), CARD, 24)
                _put(im, icon, x + 50, 426, PAPER if active else "#63848C")
            _center(
                d,
                320,
                427,
                f"{self.page + 1} / {(count + PAGE - 1) // PAGE}   ·   左右滑动翻页",
                17,
                DIM,
            )
        else:
            _center(d, 320, 428, "本地只读  ·  点照片放大" if count else "本地只读", 17, DIM)
        return im

    def picture(self):
        if self.detail is None:
            self.detail = decode(self.items[self.index], (1280, 960))
        if self.zoom and self.detail is not None:
            canvas = Image.new("RGB", (640, 480), "#061522")
            canvas.paste(ImageOps.fit(self.detail, canvas.size, Image.Resampling.BILINEAR))
            return canvas
        canvas, d = backdrop(f"照片  {self.index + 1} / {len(self.items)}", "返回桌面  ›")
        if self.detail is None:
            _center(d, 320, 231, "这张照片暂时无法预览", 20, DIM)
        else:
            scaled = ImageOps.contain(self.detail, (640, 312), Image.Resampling.BILINEAR)
            canvas.paste(scaled, ((640 - scaled.width) // 2, 244 - scaled.height // 2))
        hint = "左右滑动切换照片   ·   点按全屏" if self.detail is not None else "未能加载原图"
        _center(d, 320, 434, hint, 17, DIM)
        return canvas

    def move(self, step):
        if self.index is not None:
            dst = max(0, min(len(self.items) - 1, self.index + step))
            if self.index != dst:
                self.index = dst
                self.detail = None
        elif 0 <= self.page + step and (self.page + step) * PAGE < len(self.items):
            self.page += step
            self.load()

    def release(self, x, y, dx, dy, travel):
        if abs(dx) >= 52 and abs(dx) > abs(dy) and not reserved(x, y):
            self.move(1 if dx < 0 else -1)
        elif travel < 35:
            if self.index is not None:
                if self.detail is not None and (self.zoom or 88 <= y <= 400):
                    self.zoom = not self.zoom
            elif 397 <= y <= 456 and len(self.items) > PAGE:
                if 20 <= x <= 120:
                    self.move(-1)
                if 520 <= x <= 620:
                    self.move(1)
            elif x >= 18 and y >= 94:
                col, ox = divmod(x - 18, 204)
                row, oy = divmod(y - 94, 149)
                i = self.page * PAGE + row * 3 + col
                if col < 3 and row < 2 and ox < 194 and oy < 137 and i < len(self.items):
                    self.index = i

    def back(self):
        if self.zoom:
            self.zoom = False
        elif self.index is not None:
            dst = self.index // PAGE
            self.index = self.detail = None
            if self.page != dst:
                self.page = dst
                self.load()
        else:
            return "home"


def release(page, x, y, dx, dy, travel):
    action = edge(x, y, dx, dy)
    if action == "back":
        return page.back()
    if action:
        return action
    # Cancelled gestures on top of the gallery controls must not open an
    # image, turn a page, or close the current one as an ordinary tap.
    if travel >= 16 and reserved(x, y):
        return
    if travel < 35 and 23 <= y < 79 and not getattr(page, "zoom", False):
        if 14 <= x < 80:
            return page.back()
        if 447 <= x < 622:
            return "home"
    return page.release(x, y, dx, dy, travel)


def interact(host, page, opening=None):
    blocked = True
    dirty = True
    press = None
    panel = getattr(host, "controls", None)
    while not host.ending:
        if host.app.need_exit():
            host.app.set_exit_flag(False)
            if panel and panel.back():
                continue
            return "home"
        moving = press or (panel and panel.moving)
        x, y, down = (
            host.touch.read0() if moving and hasattr(host.touch, "read0") else host.touch.read()
        )
        if blocked:
            blocked = bool(down)
        elif panel and panel.input(x, y, down):
            pass
        elif down:
            if press is None:
                press = (x, y)
                travel = 0
            end = (x, y)
            travel = max(travel, abs(x - press[0]) + abs(y - press[1]))
        elif press:
            a, b = press
            press = None
            result = release(page, a, b, end[0] - a, end[1] - b, travel)
            if result == "settings" and panel:
                panel.open()
            elif result:
                return result
            dirty = True
        busy = False
        if not down and not dirty and isinstance(page, Gallery):
            busy = page.advance()
        host.activity_tick()
        changed = host.bar and host.bar.poll()
        if dirty or busy or changed or time.monotonic() >= page.deadline:
            pic = page.draw()
            if opening and hasattr(host, "reveal_page"):
                host.reveal_page(pic, host.tile_center(opening))
                opening = None
            else:
                host.paint(pic)
            dirty = False
        if not down:
            host.standby.maintain(False)
        host.wait_desktop(12 if down or busy else 90)
    return "home"


def visit(host, update, item):
    """Called after releasing the companion. The shell remains the sole input owner."""
    from native_return import NEXT

    name = item["id"]
    if name not in ("settings", "photos"):
        raise ValueError("Unknown system page")
    update("system " + name)
    host.confirm = host.switch_card = None
    try:
        result = interact(host, Settings(host) if name == "settings" else Gallery(), name)
    except (OSError, ValueError, RuntimeError, MemoryError):
        host.warning(item)
        return
    finally:
        host.wait_lift = True
        if getattr(host, "controls", None):
            host.controls.bind()
            host.panel_frame = None
    if NEXT.exists():
        host.ending = True
        return
    host.ui.settings = result == "settings"
    if not host.ending:
        if getattr(host, "format", None) == b"R":
            host.return_page(host.buffer, host.tile_center(name), shade=host.ui.settings)
        else:
            host.home()
