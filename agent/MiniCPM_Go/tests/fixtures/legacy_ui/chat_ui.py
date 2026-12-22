"""Low-resolution touch controls. All symbols are drawn locally and cached by color."""

from functools import lru_cache
from PIL import Image, ImageDraw
from pathlib import Path

BG, CARD, TEXT, MUTE = "#F3F6FA", "#FFFFFF", "#192A39", "#596D80"
MINT, GOLD, INK = "#007F71", "#A7550A", "#FFFFFF"
LINE, TINT, TEAL = "#E1E7ED", "#DDF3ED", "#006858"
RED = "#BE433F"


@lru_cache(48)
def symbol(name, color, size):
    s = 4
    im = Image.new("RGBA", (32 * s, 32 * s))
    d = ImageDraw.Draw(im)

    def line(*pts, w=2.2):
        d.line(
            [(round(x * s), round(y * s)) for x, y in pts],
            fill=color,
            width=round(w * s),
            joint="curve",
        )

    def rect(x, y, r, b, radius=3, fill=False):
        d.rounded_rectangle(
            (x * s, y * s, r * s, b * s),
            radius * s,
            outline=color,
            width=2 * s,
            fill=color if fill else None,
        )

    def circle(x, y, r):
        d.ellipse(((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s), outline=color, width=2 * s)

    if name == "menu":
        for y, x in [(8, 28), (16, 21), (24, 25)]:
            line((4, y), (x, y))
    if name == "home":
        line((2, 15), (16, 3), (30, 15))
        line((6, 12), (6, 28), (13, 28), (13, 19), (19, 19), (19, 28), (26, 28), (26, 12))
    if name == "screen":
        rect(3, 4, 28, 22)
        line((11, 28), (18, 28))
        line((15, 22), (15, 28))
        line((27, 27), (23, 21), (21, 24), (19, 14), (29, 19), (25, 20), (29, 26))
    if name == "plus":
        line((5, 16), (27, 16))
        line((16, 5), (16, 27))
    if name == "new":
        line((14, 6), (6, 6), (5, 8), (5, 26), (24, 26), (26, 25), (26, 17))
        line((12, 20), (13, 15), (24, 4), (28, 8), (17, 19), (12, 20))
    if name == "tasks":
        rect(6, 5, 26, 28)
        rect(11, 3, 21, 8, 2, True)
        line((10, 16), (14, 20), (22, 12))
    if name == "mic":
        rect(11, 2, 21, 19, 5)
        d.arc((6 * s, 5 * s, 26 * s, 24 * s), 0, 180, fill=color, width=2 * s)
        line((16, 24), (16, 29))
        line((11, 29), (21, 29))
    if name == "camera":
        line((4, 9), (10, 9), (13, 5), (20, 5), (23, 9), (28, 9), (29, 26), (3, 26), (3, 9), (5, 9))
        circle(16, 17, 5)
    if name == "key":
        rect(2, 6, 30, 26, 4)
        for y in (12, 17):
            for x in range(7, 28, 5):
                line((x - 1, y), (x + 1, y))
        line((10, 21), (22, 21))
    if name == "folder":
        line((3, 24), (3, 6), (12, 6), (16, 10), (28, 10), (28, 24), (27, 26), (4, 26), (3, 24))
        line((4, 14), (28, 14))
    if name == "stats":
        line((2, 16), (8, 16), (12, 6), (18, 26), (22, 16), (30, 16))
    if name == "note":
        rect(6, 4, 26, 28, 4)
        for i in range(3):
            line((11, 10 + i * 6), (17 if i == 2 else 21, 10 + i * 6))
    if name == "go":
        for i, h in enumerate((8, 17, 26, 14, 9)):
            x = 3 + i * 5.5
            rect(x, 16 - h / 2, x + 3.5, 16 + h / 2, 1.75, True)
    if name == "chat":
        line((4, 27), (4, 7), (6, 5), (26, 5), (28, 7), (28, 20), (26, 22), (11, 22), (4, 27))
        for x in (10, 16, 22):
            line((x - 1, 14), (x + 1, 14), w=3)
    if name == "arrow":
        line((11, 6), (21, 16), (11, 26))
    if name == "down":
        line((7, 11), (16, 20), (25, 11))
    if name == "close":
        line((7, 7), (25, 25))
        line((7, 25), (25, 7))
    if name == "stop":
        rect(6, 6, 26, 26, 5, True)
    if name == "tools":
        for x in (4, 18):
            for y in (4, 18):
                rect(x, y, x + 10, y + 10, 2)
    if name == "check":
        line((5, 16), (12, 23), (27, 8))
    return im.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(1)
def syllables():
    return dict(
        line.split()
        for line in Path(__file__).with_name("pinyin.txt").read_text("utf8").splitlines()
    )


class ChatUI:
    def glyph(self, name, x, y, color=TEXT, size=26):
        icon = symbol(name, color, size)
        self.im.paste(icon, (x - size // 2, y - size // 2), icon)

    def target(self, x, y, sym, key, diam=54, bg=CARD, fg=TEXT, size=27):
        r = diam // 2
        self.box((x - r, y - r, x + r, y + r), key, bg, r)
        self.glyph(sym, x, y, fg, size)

    def shade(self):
        # Replace hit targets together with the pixels. Taps on the backdrop
        # only dismiss the sheet, never activate voice or a task underneath.
        mask = Image.new("RGB", self.im.size, "#102334")
        self.im = Image.blend(self.im, mask, 0.39)
        self.d = ImageDraw.Draw(self.im)
        self.actions = [((0, 0, 639, 479), "dismiss")]

    def drawer(self):
        self.shade()
        self.box((-36, 0, 421, 479), "noop", CARD, 26)
        self.glyph("go", 39, 36, MINT, 33)
        self.text(69, 35, "MiniCPM Go", 24, TEXT)
        self.button((237, 11, 345, 59), "快捷工具", "quick-panel", TINT, 18)
        self.target(379, 35, "close", "dismiss", 48, BG)
        for i, (label, key, ic) in enumerate(
            [
                ("新对话", "new", "new"),
                ("全部会话", "会话", "chat"),
                ("工作区文件", "文件", "folder"),
                ("本会话任务", "任务", "tasks"),
                ("工作记录", "记录", "note"),
                ("全部功能", "功能", "tools"),
            ]
        ):
            x, y = 18 + i % 2 * 194, 74 + i // 2 * 59
            self.box((x, y, x + 184, y + 51), key, TINT if i == 0 else BG, 14)
            self.glyph(ic, x + 25, y + 25, MINT if i == 0 else MUTE, 23)
            self.text(x + 46, y + 25, label, 19, TEAL if i == 0 else TEXT)
        self.text(23, 274, "最近会话", 17, MUTE)
        self.permission_button(118, 251)
        self.actions.append(((252, 250, 412, 295), "fork"))
        self.text(276, 274, "建立分支", 17, MINT)
        self.glyph("new", 374, 274, MINT, 20)
        for i, s in enumerate(self.recents[:2]):
            y = 295 + 52 * i
            on = s["active"] == "1"
            self.box((17, y, 399, y + 47), ("session", s["id"]), TINT if on else CARD, 13)
            self.glyph("chat", 40, y + 24, MINT if on else MUTE, 22)
            self.text(63, y + 23, s["name"], 19, TEAL if on else TEXT, 285)
            if on:
                self.glyph("check", 372, y + 23, MINT, 23)
        self.d.line((18, 407, 400, 407), fill=LINE)
        for i, (name, key) in enumerate(
            [("后台任务", "后台中心"), ("AI 操作", "屏幕操作"), ("宠物", "pet:open")]
        ):
            x = 18 + i * 130
            self.button((x, 416, x + 121, 468), name, key, BG, 18)

    def permission_button(self, x, y):
        from harness import execution_mode

        direct = execution_mode(self.sid) == "full"
        self.button(
            (x, y, x + 116, y + 44),
            "完全权限" if direct else "逐项确认",
            "execution-mode",
            "#FFEAC7" if direct else TINT,
            17,
        )

    def quick_panel(self):
        """Right-hand shortcuts are peers of the session drawer, not a subpage."""
        self.shade()
        self.box((102, 0, 675, 479), "noop", CARD, 26)
        self.glyph("tools", 144, 35, MINT, 30)
        self.text(171, 34, "快捷工具", 24, TEXT)
        self.permission_button(270, 13)
        self.button((399, 11, 555, 59), "全部功能", "功能", BG, 19)
        self.target(597, 35, "close", "dismiss", 48, BG)
        for i, (label, hint, icon, key, tint, color) in enumerate(
            (
                ("AI 操作", "让 AI 看屏幕完成目标", "screen", "屏幕操作", TINT, TEAL),
                ("后台任务", "运行状态与后台语音", "stats", "后台中心", "#E8EEFF", "#365FAF"),
            )
        ):
            x = 121 + i * 256
            self.box((x, 71, x + 245, 155), key, tint, 16)
            self.glyph(icon, x + 28, 97, color, 26)
            self.text(x + 49, 96, label, 21, color)
            self.text(x + 17, 130, hint, 17, color)
        groups = (
            (
                "工作区",
                (
                    ("本会话任务", "任务"),
                    ("文件", "文件"),
                    ("全局搜索", "全局搜索"),
                    ("目标与计划", "目标与计划"),
                    ("自动化", "自动化"),
                    ("我的收藏", "技能库"),
                ),
            ),
            (
                "工具与扩展",
                (
                    ("本机终端", "终端"),
                    ("SSH 主机", "lab:hosts"),
                    ("长期智能体", "agents:home"),
                    ("插件市场", "lab:market"),
                    ("代码插件", "plugin:home"),
                    ("社区", "community:home"),
                ),
            ),
        )
        for row, (title, entries) in enumerate(groups):
            y = 177 + 153 * row
            self.text(126, y, title, 17, MUTE)
            if row == 0:
                self.button((260, 157, 427, 191), "记忆", "context:memory", TINT, 17)
                self.button((443, 157, 621, 191), "Agent 技能", "context:skills", TINT, 17)
            for i, (label, key) in enumerate(entries):
                x, t = 121 + 169 * (i % 3), y + 18 + (i // 3) * 59
                self.button((x, t, x + 161, t + 52), label, key, BG, 18)

    def toolbar(self, h):
        self.target(43, 42, "menu", "drawer", 56)
        self.text(87, 28, h["session"]["name"], 24, TEXT, 170)
        self.actions.append(((75, 6, 403, 77), "更多"))
        self.d.ellipse((88, 52, 97, 61), fill=MINT if h["key"] == "yes" else GOLD)
        self.text(
            107,
            56,
            "MiniCPM-o 4.5"
            if self.live and self.live.active and self.live.casual
            else "MiniCPM-o 5",
            16,
            MUTE,
        )
        self.glyph("down", 245, 56, MUTE, 17)
        self.target(449, 42, "tools", "quick-panel")
        if h["jobs"]:
            self.d.ellipse((461, 17, 475, 31), fill="#EB8E3D")
        self.target(518, 42, "new", "new")
        self.target(588, 42, "home", "exit")
        self.d.line((19, 82, 621, 82), fill=LINE)

    def suggestions(self):
        self.glyph("go", 211, 135, MINT, 49)
        self.text(249, 133, "MiniCPM Go", 32, TEXT)
        for i, (icon, title, detail, key, accent, tint) in enumerate(
            [
                ("stats", "查看板况", "内存、存储和运行时间", "metrics", MINT, TINT),
                ("camera", "拍照分析", "看图问答与文档识别", "拍照", "#3A64C8", "#E5ECFE"),
                ("screen", "AI 操作", "让 AI 看屏幕完成目标", "屏幕操作", "#A55616", "#FFF0DD"),
                ("tasks", "后台任务", "查看任务与后台语音", "后台中心", "#7759BC", "#F1EBFF"),
            ]
        ):
            x, y = 17 + i % 2 * 308, 186 + i // 2 * 91
            self.box((x, y, x + 295, y + 81), key, CARD, 18)
            self.target(x + 38, y + 40, icon, key, 46, tint, accent, 27)
            self.text(x + 73, y + 25, title, 21, TEXT)
            self.text(x + 73, y + 55, detail, 16, MUTE, 214)

    def composer(self, active, v):
        self.box((14, 382, 626, 468), None, CARD, 35)
        if self.background_seconds:
            self.glyph("mic", 54, 426, RED, 29)
            self.text(88, 425, "后台语音中  " + str(self.background_seconds) + " 秒", 22, RED)
            self.button((395, 393, 617, 457), "结束后台语音", "end-bg", RED, 20)
            return
        if active:
            self.button((23, 392, 157, 458), "开麦" if v.muted else "静音", "mute", TINT, 21)
            self.box((164, 392, 419, 458), "interrupt", CARD, 22)
            self.glyph("go", 198, 425, MINT, 34)
            self.text(227, 410, "静音" if v.muted else v.status, 19, MINT, 184)
            self.text(
                227,
                440,
                getattr(v, "agent_status", "") or ("视频中 · 点此打断" if v.video else "点此打断"),
                16,
                MUTE,
                183,
            )
            self.box((427, 392, 617, 458), "stop", RED, 29)
            self.glyph("stop", 461, 425, CARD, 22)
            self.text(483, 424, "结束通话", 22, CARD)
        else:
            self.target(57, 425, "plus", "attach", 61, BG)
            self.box((97, 392, 469, 458), "voice", MINT, 32)
            self.glyph("mic", 212, 426, CARD, 32)
            self.text(246, 423, "开始语音", 24, CARD)
            self.target(513, 425, "camera", "拍照", 58, BG)
            self.target(582, 425, "key", "compose", 58, BG)

    def attach_sheet(self):
        self.shade()
        self.box((0, 178, 639, 510), "noop", CARD, 28)
        self.text(24, 217, "添加到当前会话", 22, TEXT)
        self.target(589, 216, "close", "dismiss", 47, BG)
        for i, (name, key, sym) in enumerate(
            [
                ("照片与文档", "拍照", "camera"),
                ("引用文件", "文件", "folder"),
                ("写笔记", "compose_note", "note"),
                ("语音模式", "更多", "mic"),
                ("文字对话", "compose", "key"),
                ("全部功能", "功能", "tools"),
            ]
        ):
            x, y = 18 + 204 * (i % 3), 254 + 104 * (i // 3)
            self.box((x, y, x + 194, y + 93), key, BG, 18)
            self.glyph(sym, x + 97, y + 29, MINT, 29)
            self.text(x + 97 - int(self.width(name, 18) / 2), y + 67, name, 18, TEXT)

    def input_page(self):
        self.text(22, 89, self.input_text[-35:] + "│", 20, TEXT, 594)
        note = self.note_mode
        photo = bool(self.item and "photo" in self.item)
        hint = "按单字拼音选字" if self.language == "中" else "输入文字"
        candidates = syllables().get(self.pinyin, "")
        if self.pinyin:
            self.text(17, 142, self.pinyin, 21, MINT, 96)
            for i, c in enumerate(candidates[self.candidate : self.candidate + 8]):
                x = 111 + i * 57
                self.button((x, 116, x + 52, 168), c, ("choose", c), CARD, 24)
            self.button((570, 116, 628, 168), "›", "more_chars", CARD, 28)
        elif photo:
            self.text(19, 141, "输入你想问的内容，完成后回到照片预览", 18, MUTE)
        else:
            self.text(
                19, 141, hint if note or self.input_text else "直接说出你的目标", 18, MUTE, 227
            )
            self.button(
                (262, 116, 442, 167), "本地笔记", "compose_note", TINT if note else CARD, 18
            )
            self.button((451, 116, 627, 167), "助手对话", "compose", CARD if note else TINT, 18)
        lines = (
            ("1234567890", "-_/.:?!@+", "()#[]=&")
            if self.language == "123"
            else ("qwertyuiop", "asdfghjkl", "zxcvbnm")
        )
        for row, line in enumerate(lines):
            y = 177 + row * 71
            for col, c in enumerate(line):
                x = 7 + row * 31 + col * 63
                c = c.upper() if self.upper else c
                self.button((x, y, x + 58, y + 63), c, ("type", c), CARD, 24)
        self.button((516, 319, 631, 382), "退格", "delete", LINE, 20)
        self.button((7, 391, 93, 467), self.language, "lang", CARD, 20)
        self.button((99, 391, 182, 467), "Aa", "shift", CARD, 20)
        self.button((188, 391, 409, 467), "空格", "space", CARD, 21)
        self.button(
            (415, 391, 631, 467),
            "完成" if photo else "保存笔记" if note else "发送",
            "send",
            MINT,
            22,
        )

    def edit(self, key):
        if key == "lang":
            self.pinyin = ""
            self.language = {"中": "EN", "EN": "123", "123": "中"}[self.language]
            self.upper = False
        elif key == "shift":
            self.pinyin = ""
            self.language = "EN"
            self.upper = not self.upper
        elif key == "delete":
            if self.pinyin:
                self.pinyin = self.pinyin[:-1]
            else:
                self.input_text = self.input_text[:-1]
        elif key == "space":
            self.input_text += self.pinyin or " "
            self.pinyin = ""
        elif key == "more_chars":
            self.candidate += 8
            if self.candidate >= len(syllables().get(self.pinyin, "")):
                self.candidate = 0
            return
        elif key == "send":
            if self.pinyin and syllables().get(self.pinyin):
                raise ValueError("请先选字，或按空格保留拼音")
            text = (self.input_text + self.pinyin).strip()
            if not text:
                raise ValueError("请先输入内容")
            target = None
            if self.note_mode:
                self.call("note", text=text, _sid=self.sid)
            else:
                target = self.submit_chat(text)
            self.input_text = self.pinyin = ""
            self._prefilled = False
            # The validated hand-off uses the current item's gesture steps.
            if not (
                (target and target.startswith("gesture:"))
                or self.page in ("记忆", "Agent 技能")
                or (
                    self.page == "详情"
                    and ((self.item or {}).get("sequence") or (self.item or {}).get("local"))
                )
            ):
                self.goto("首页")
            self.candidate = 0
            return target
        elif isinstance(key, tuple) and key[0] == "choose":
            self.input_text += key[1]
            self.pinyin = ""
        elif isinstance(key, tuple) and key[0] == "type":
            if self.language == "中":
                self.pinyin = (self.pinyin + key[1])[:6]
            else:
                self.input_text += key[1]
        self.candidate = 0
