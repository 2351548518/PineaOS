"""Local, single-session actions. No upload, persisted coordinates or arbitrary commands."""

import hashlib
import stat
import time
import zlib

from PIL import Image, ImageDraw

ZERO = (0, 0, 0)
MODE, BACK = (54, 452), (24, 24)
_ENTRY = "1e452c5b11881d410a90bc2e780908c77b250d0876b50f7c1aaac2b6fd2484af"
_PAGES = (
    "55f157f561166dc6fc21ddc59ecca0df2072436f263d0d2de0c1e4f5cf3d1ad8",
    "be53f4acca09ba8ebdfa150dd3aaf7513e878073f97f9830fae5eb2feb86ec87",
)
_ADAPTER = "883bc3bd9659f91ddabdaa4d78d3b22e92bd54fde56498bd78bad90e00971c0f"


def trusted_benchmark():
    from session import APPS, SDK_ROOT, verified, sdk_ready

    try:
        root = SDK_ROOT.resolve(strict=True)
        if (
            root.parent != SDK_ROOT.parent
            or not root.name.startswith("rust-")
            or SDK_ROOT.lstat().st_uid
            or not verified("benchmark")
            or not sdk_ready("benchmark")
        ):
            return False
        folder = root / "benchmark"
        for parent in (SDK_ROOT.parent, root, folder, root / "sdk"):
            info = parent.lstat()
            if info.st_uid or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
                return False
        for path, digests in (
            (APPS / "benchmark/main.py", (_ENTRY,)),
            (folder / "libapp.so", _PAGES),
            (folder / "benchmark_adapter.py", (_ADAPTER,)),
        ):
            info = path.lstat()
            if (
                path.resolve() != path
                or info.st_uid
                or info.st_mode & 0o022
                or info.st_nlink != 1
                or not stat.S_ISREG(info.st_mode)
                or not 0 < info.st_size < 4 * 1024 * 1024
                or hashlib.sha256(path.read_bytes()).hexdigest() not in digests
            ):
                return False
        return SDK_ROOT.resolve(strict=True) == root
    except (OSError, RuntimeError):
        return False


def menu_signature(frame):
    """Accept only PineaBench v2's five-tab, 640x480 RGB selector."""
    op, raw = frame
    if op != b"R" or len(raw) != 640 * 480 * 3:
        return None
    button, active, card = bytes.fromhex("2a5263"), bytes.fromhex("aef4db"), bytes.fromhex("204557")

    def pixel(x, y):
        i = (640 * y + x) * 3
        return raw[i : i + 3]

    if not (
        pixel(51, 414) == pixel(181, 446) == pixel(470, 35) == pixel(602, 60) == button
        and pixel(455, 414) == pixel(581, 446) == active
        and pixel(37, 246) == pixel(607, 294) == card
    ):
        return None
    selected = []
    for i in range(5):
        x = 20 + 122 * i
        color = pixel(x + 23, 110)
        if color != pixel(x + 89, 141) or color not in (button, active):
            return None
        if color == active:
            selected.append(i)
    if len(selected) != 1:
        return None

    def area(l, t, r, b):
        return b"".join(raw[(y * 640 + l) * 3 : (y * 640 + r) * 3] for y in range(t, b))

    title = area(44, 192, 320, 235)
    number = area(282, 411, 358, 448)
    if (
        max(title) < 175
        or max(number) < 135
        or max(area(36, 33, 56, 62)) < 175
        or max(area(73, 417, 167, 444)) < 168
        or min(area(470, 417, 570, 444)) > 120
        or max(area(486, 32, 589, 63)) < 168
    ):
        return None
    return zlib.crc32(title), selected[0], zlib.crc32(number)


class Routine:
    """Fixed local plans. No model output or user text can supply a control target."""

    RUNNING = {"arm", "mode", "observe", "checked", "back", "exit", "walk"}

    def __init__(self, app, frame, desktop=None, clock=time.monotonic):
        self.app = app
        self.desktop = desktop
        self.clock = clock
        self.down = None
        self.dirty = True
        self.phase = "confirm"
        self.reason = ""
        self.page = 0
        self.steps = 0
        self.observed = 0
        self.last_seen = None
        self.selected = None
        self.signature = None
        if app == "benchmark":
            self.signature = menu_signature(frame)
            if not self.signature or not trusted_benchmark():
                self.halt("当前画面或版本不匹配，请回到跑分选择页。")
        elif app == "pineadesk" and desktop:
            current = desktop(0)
            if not current or not current[1]:
                self.halt("桌面已变化，请重新选择。")
            else:
                self.origin, self.apps, _ = current
                self.phase = "pick"
        else:
            self.halt("此应用仅允许逐次确认。")

    @property
    def running(self):
        return self.phase in self.RUNNING

    def halt(self, reason):
        self.phase, self.reason, self.dirty = "halt", reason, True

    def change(self, phase, delay=0):
        self.phase, self.due, self.dirty = phase, self.clock() + delay, True

    def observe(self, frame):
        if not self.running or self.app != "benchmark" or self.phase == "exit":
            return
        sig = menu_signature(frame)
        if not sig:
            self.halt("未识别出选择页，已停止。")
            return
        self.last_seen = self.clock()
        if self.phase == "observe":
            if sig == self.signature and self.selected is None:
                return
            if (
                sig[1] != (self.signature[1] + 1) % 5
                or sig[0] == self.signature[0]
                or sig[2] == self.signature[2]
                or self.selected not in (None, sig)
            ):
                self.halt("模式名称、选项卡与页码没有同步切换。")
                return
            if self.selected is None:
                self.selected, self.changed_at = sig, self.clock()
        elif sig != self.signature:
            self.halt("选择页已变化，已停止。")

    def _walk(self):
        current = self.desktop(0)
        if not current or current[:2] != (self.expected, self.apps):
            self.halt("当前页或应用列表已变，已停止。")
            return
        if self.expected == self.destination:
            app = self.apps[self.selected][0]
            self.rect = next((rect for rect, action in current[2] if app == action), None)
            if self.rect is None:
                self.halt("目标图标已移动，已停止。")
            else:
                self.change("found")
            return
        if self.steps >= 8:
            self.halt("本次最多翻动 8 页。")
            return
        direction = 1 if self.destination > self.expected else -1
        updated = self.desktop(direction)
        self.steps += 1
        self.expected += direction
        if not updated or updated[:2] != (self.expected, self.apps) or updated[2] == current[2]:
            self.halt("没有观察到预期的新页面，已停止。")
            return
        self.change("walk", 0.5)

    def poll(self):
        now = self.clock()
        if self.running and now >= self.deadline:
            self.halt("等待变化超时，已停止。")
        elif (
            self.running
            and self.app == "benchmark"
            and self.phase != "exit"
            and self.last_seen is not None
            and now - self.last_seen > 0.45
        ):
            self.halt("应用画面已停更，已停止。")
        elif self.phase == "walk" and now >= self.due:
            self._walk()
        changed, self.dirty = self.dirty, False
        return changed

    def _next_event(self):
        now = self.clock()
        if now >= self.deadline:
            self.halt("操作超时，已停止。")
            return ZERO
        if self.app == "benchmark" and self.phase != "exit":
            if self.last_seen is None:
                return ZERO
            if now - self.last_seen > 0.45:
                self.halt("应用画面已停更，已停止。")
                return ZERO
        if self.phase in ("arm", "checked") and now >= self.due and not trusted_benchmark():
            self.halt("应用版本已变化，已停止。")
            return ZERO
        if self.phase == "arm" and now >= self.due:
            self.change("mode", 0.11)
        if self.phase == "mode":
            if now < self.due:
                return (*MODE, 1)
            self.change("observe")
            return (*MODE, 0)
        if self.phase == "checked" and now >= self.due:
            self.change("back", 0.11)
        if self.phase == "back":
            if now < self.due:
                return (*BACK, 1)
            self.change("exit")
            return (*BACK, 0)
        return ZERO

    def touch(self, x, y, down, last):
        """None ends the plan and drops the physical contact until lift."""
        if self.running:
            if down:
                return None
            if self.app == "benchmark" and self.phase != "exit":
                # Rust pages send new pixels only when state changes. Each
                # direct T request is a live heartbeat, never a substitute for
                # the new RGB frame required by observe() after a mode tap.
                now = self.clock()
                if self.last_seen is not None and now - self.last_seen > 0.45:
                    self.halt("应用触摸请求已停更，已停止。")
                    return ZERO
                expected = (
                    self.selected if self.phase == "observe" and self.selected else self.signature
                )
                if menu_signature(last) != expected:
                    self.halt("选择页已变化，已停止。")
                    return ZERO
                self.last_seen = now
                if self.phase == "observe" and self.selected and now - self.changed_at >= 0.1:
                    self.signature = self.selected
                    self.change("checked", 0.55)
            return self._next_event()
        if down:
            if self.down is None:
                self.down = (x, y)
            elif abs(self.down[0] - x) + abs(self.down[1] - y) > 22:
                self.down = (-1000, -1000)
            return ZERO
        if self.down is None:
            return ZERO
        (x, y), self.down = self.down, None
        if self.phase in ("halt", "found") or (x >= 485 and 0 <= y < 62):
            return None
        if self.phase == "pick":
            if 390 <= y <= 465:
                if 16 <= x < 168:
                    self.page = max(0, self.page - 1)
                elif 472 <= x < 624:
                    self.page = min((len(self.apps) - 1) // 8, self.page + 1)
                self.dirty = True
            elif 76 <= y < 380 and 16 <= x < 624:
                col, row = (x - 16) // 309, (y - 76) // 76
                idx = self.page * 8 + row * 2 + col
                if (x - 16) % 309 < 299 and (y - 76) % 76 < 68 and idx < len(self.apps):
                    self.selected = idx
                    self.destination = idx // 8
                    if abs(self.origin - self.destination) > 8:
                        self.halt("目标距离超过 8 页，请先手动翻页。")
                    else:
                        self.change("confirm")
        elif self.phase == "confirm" and 372 <= y <= 458:
            if 16 <= x <= 308:
                return None
            if 332 <= x <= 624:
                if self.app == "benchmark":
                    if not trusted_benchmark() or menu_signature(last) != self.signature:
                        self.halt("版本或画面已变化，已取消。")
                    else:
                        self.deadline = self.clock() + 5
                        self.change("arm", 0.48)
                else:
                    self.deadline = self.clock() + 8
                    self.expected = self.origin
                    self.change("walk", 0.4)
        return ZERO

    def draw(self, frame):
        from desktop_ui import _text, _box, _center, PAGE, PAPER, MUTED, TEAL, INK, AMBER
        from lens import picture

        if self.running or self.phase == "found":
            im = picture(*frame)
            d = ImageDraw.Draw(im)
            if self.phase == "found":
                box = self.rect
                d.rounded_rectangle(box, radius=21, outline=TEAL, width=5)
                text = "找到「" + self.apps[self.selected][1] + "」 · 轻触退出"
            elif self.phase == "walk":
                text = f"正在找图标  ·  第 {self.expected + 1} 页  ·  触摸停止"
            elif self.phase in ("checked", "back", "exit"):
                text = "2 / 2    已核对新模式，准备返回  ·  触摸停止"
            elif self.phase == "observe":
                text = "1 / 2    核对模式名、选项卡和页码  ·  触摸停止"
            else:
                text = "1 / 2    切换下一个模式  ·  触摸停止"
            _box(im, (78, 57, 562, 116), INK, 18)
            _center(d, 320, 86, text, 19, PAPER, 454)
            return im
        im = Image.new("RGB", (640, 480), PAGE)
        d = ImageDraw.Draw(im)
        title = "查找应用" if self.app == "pineadesk" else "模式巡览"
        _text(d, 20, 33, title, 25, INK, strong=True)
        _text(d, 170, 33, "仅在本机运行", 17, MUTED)
        _box(im, (491, 6, 627, 57), PAPER, 18)
        _center(d, 559, 31, "关闭", 19)
        if self.phase == "pick":
            for i, (_, label) in enumerate(self.apps[self.page * 8 : self.page * 8 + 8]):
                x, y = 16 + i % 2 * 309, 76 + i // 2 * 76
                _box(im, (x, y, x + 299, y + 68), PAPER, 17)
                _center(d, x + 149, y + 34, label, 20, INK, 265)
            for x, name in ((16, "上一页"), (472, "下一页")):
                _box(im, (x, 390, x + 152, 465), TEAL, 19)
                _center(d, x + 76, 426, name, 20, PAPER)
            _center(d, 320, 426, f"{self.page + 1} / {(len(self.apps) + 7) // 8}", 20)
        elif self.phase == "halt":
            _box(im, (18, 94, 622, 388), PAPER, 24)
            _center(d, 320, 208, self.reason, 22, AMBER, 568)
            _center(d, 320, 276, "轻触屏幕，返回手动操作", 18, MUTED)
        else:
            if self.app == "benchmark":
                lines = (
                    "切换模式并返回桌面",
                    "1    点切换模式，核对标题和选项卡",
                    "2    确认已切换后，点左上角返回",
                    "不会点开始测试，也不会运行跑分。",
                )
            else:
                lines = (
                    "定位「" + self.apps[self.selected][1] + "」",
                    f"从第 {self.origin + 1} 页走到第 {self.destination + 1} 页",
                    "逐页核对应用列表，并标出图标",
                    "只翻页和定位，不会打开任何应用。",
                )
            _box(im, (17, 79, 623, 349), PAPER, 25)
            for i, line in enumerate(lines):
                _text(d, 44, 118 + i * 48, line, 24 if i == 0 else 20, INK, 553, strong=i == 0)
            _text(d, 44, 310, "运行中触摸任意位置即可停止。", 18, AMBER)
            for x, name, bg in ((16, "取消", PAPER), (332, "允许本次", TEAL)):
                _box(im, (x, 372, x + 292, 458), bg, 22)
                _center(d, x + 146, 414, name, 22, INK if x == 16 else PAPER)
        return im
