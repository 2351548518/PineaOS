"""Touch interface for bounded local jobs. No command executes in this foreground process."""

from contextlib import contextmanager
from datetime import datetime
import shlex

from chat_ui import ChatUI, BG, CARD, TEXT, MUTE, MINT, TINT, GOLD

DARK = "#132934"
PALE = "#DDF0F5"
AQUA = "#84E8C7"
AMBER = "#FFCA80"
STATE = {
    "running": "运行中",
    "queued": "排队中",
    "review": "待确认",
    "cancelled": "已停止",
    "paused": "已暂停",
    "failed": "失败",
    "done": "已完成",
}
QUICK = [
    ("列出文件", "ls"),
    ("代码检查", "check"),
    ("监测板况", "sample 8"),
    ("空间占用", "du"),
    ("剩余存储", "df"),
    ("启动时长", "uptime"),
    ("计算器", "calc "),
    ("搜索正文", "grep "),
    ("查看语法", "help"),
]
KEY_FIELDS = ("input_text", "pinyin", "candidate", "language", "upper", "note_mode")


class TerminalUI:
    """Mixin for Panel. All keys stay inside the terminal until an explicit navigation."""

    def _term_page(self, mode):
        self.pos = 0
        self.item["mode"] = mode
        self.item["back"] = self.item["origin"] if mode == "console" else "终端"

    def _term_request(self, route, **args):
        return self.call(route, _sid=self.item["sid"], **args)

    def _term_send(self, cmd):
        cmd = cmd.strip()
        if not cmd or len(cmd.encode()) > 768:
            raise ValueError("请输入一行不超过 768 字节的命令")
        reply = self._term_request("tasks", op="add", kind="terminal", text=cmd)
        self.item["selected"] = str(reply["id"])
        self._term_page("console")

    def _term_edit(self, draft):
        self.item["keyboard"] = dict(zip(KEY_FIELDS, [draft, "", 0, "EN", False, False]))
        self._term_page("keyboard")

    @contextmanager
    def _term_keyboard(self):
        # Share the existing Chinese/English keypad without changing the chat draft.
        draft = self.item["keyboard"]
        old = {k: getattr(self, k) for k in KEY_FIELDS}
        try:
            self.__dict__.update(draft)
            yield
        finally:
            for k in KEY_FIELDS:
                draft[k] = getattr(self, k)
            self.__dict__.update(old)

    def _term_input(self):
        with self._term_keyboard():
            ChatUI.input_page(self)
            if not self.pinyin:
                self.box((5, 114, 635, 170), "ignore", BG)
                for i, ch in enumerate(("|", "*", "%", '"', "_", "-", "+")):
                    x = 7 + 74 * i
                    self.button((x, 116, x + 68, 168), ch, ("type", ch), TINT, 23)
                self.button((525, 116, 630, 168), "清空", "clear", CARD, 19)
            self.button((415, 391, 631, 467), "后台执行", "send", MINT, 21)

    def _term_paginate(self, length, page_size):
        pages = max(1, (length + page_size - 1) // page_size)
        self.pos = max(0, min(self.pos, pages - 1))
        return self.pos * page_size, pages

    def _term_rows(self, entries):
        start, pages = self._term_paginate(len(entries), 4)
        for i, (title, sub, action) in enumerate(entries[start : start + 4]):
            y = 74 + i * 81
            self.box((17, y, 623, y + 74), action, CARD, 15)
            self.text(33, y + 22, title, 21, TEXT, 533)
            self.text(33, y + 54, sub, 16, MUTE, 550)
            self.glyph("arrow", 591, y + 36, MINT, 19)
        if not entries:
            self.text(28, 142, "还没有可选文件", 24, TEXT)
            self.text(28, 199, "可以在对话中让助手创建一个文本文件。", 20, MUTE)
        self.button((17, 404, 194, 466), "上一页", "prev", CARD, 19)
        self.button((204, 404, 435, 466), f"终端   {self.pos + 1} / {pages}", "console", TINT, 19)
        self.button((445, 404, 623, 466), "下一页", ("next", pages), CARD, 19)

    def _term_grid(self, title, entries):
        self.text(23, 95, title, 20, MUTE, 585)
        for i, (name, cmd) in enumerate(entries):
            x, y = 17 + i % 3 * 205, 121 + i // 3 * 92
            if cmd is None:
                key = "edit"
            else:
                key = ("draft" if cmd.endswith(" ") else "run", cmd)
            self.box((x, y, x + 195, y + 82), key, CARD, 16)
            self.text(x + 15, y + 25, name, 20, TEXT, 166)
            self.text(x + 15, y + 56, "$ " + (cmd or ""), 17, MINT, 166)
        self.button((17, 407, 298, 468), "回到终端", "console", CARD, 20)
        self.button((308, 407, 623, 468), "键入命令", "edit", MINT, 20)

    def _term_output(self, data):
        cached = self.item.get("wrapped")
        if cached and cached[0] == data:
            return cached[1]
        lines = []
        # Only recalculate on new output. Cache glyph advance for long logs.
        advances = {}
        for line in data.expandtabs(4).splitlines():
            width = 0
            start = 0
            for i, ch in enumerate(line):
                if ch not in advances:
                    advances[ch] = self.width(ch, 18)
                size = max(1, advances[ch])
                if width + size > 558:
                    lines.append(line[start:i])
                    start, width = i, 0
                width += size
            lines.append(line[start:])
        self.item["wrapped"] = data, lines
        return lines

    def _term_console(self, jobs):
        state = self.item
        job = next((j for j in jobs if j["id"] == state.get("selected")), jobs[0] if jobs else None)
        state["job"] = job
        if job:
            state["selected"] = job["id"]
        tabs = jobs[:3]
        if job and job not in tabs:
            tabs[-1] = job
        for i, row in enumerate(tabs):
            x = 17 + i * 150
            name = row["text"].split(maxsplit=1)[0] if row["text"].strip() else "?"
            self.button(
                (x, 72, x + 143, 118),
                f'#{row["id"]} {name[:8]}',
                ("select", row["id"]),
                TINT if row == job else CARD,
                17,
            )
        if not jobs:
            self.text(23, 95, "本机运行   ·   退出后任务继续", 20, MUTE)
        self.button((468, 72, 623, 118), f"历史  {len(jobs)}", "history", CARD, 18)
        self.box((17, 126, 623, 334), None, DARK, 17)
        self.text(33, 149, "工作区 /" + str(state["sid"]), 16, AQUA, 215)
        label = "就绪"
        cmd = "help"
        data = "选择常用指令，或用键盘输入。\n每条命令独立运行，可在页签间切换。\n支持检查代码、处理文本和运行算术脚本。\n输入 help 可查看所有命令。"
        mode = "idle"
        if job:
            mode = job["state"]
            cmd = job["text"]
            label = STATE.get(mode, mode)
            data = job["output"] or {
                "running": "正在处理…",
                "queued": "等待上一个任务结束…",
                "review": "请在任务详情确认后再执行。",
                "cancelled": "任务已停止。",
                "paused": "已暂停，点恢复任务重新排队。",
            }.get(mode, "无输出")
        if mode == "running" and cmd.split(" ", 1)[0] == "sample":
            data = "\n".join(data.splitlines()[-5:])
        lines = self._term_output(data)
        start, pages = self._term_paginate(len(lines), 5)
        self.text(335, 149, label, 16, AMBER if mode in ("failed", "review") else AQUA, 126)
        self.text(476, 149, f"{self.pos + 1} / {pages}", 16, PALE, 113)
        self.text(33, 177, "$ " + cmd, 19, AQUA, 569)
        for i, line in enumerate(lines[start : start + 5]):
            self.text(33, 205 + i * 26, line, 18, AMBER if mode == "failed" else PALE, 578)
        self.button((17, 343, 126, 396), "上页", "prev", CARD, 18)
        self.button((133, 343, 242, 396), "下页", ("next", pages), CARD, 18)
        if mode in ("queued", "running", "paused"):
            self.button((249, 343, 421, 396), "停止任务", "cancel", GOLD, 18)
        elif mode == "review":
            self.button((249, 343, 421, 396), "查看请求", "review", GOLD, 18)
        elif job and job["output"]:
            self.button((249, 343, 421, 396), "另存日志", "save", CARD, 18)
        else:
            self.button((249, 343, 421, 396), "命令帮助", ("run", "help"), CARD, 18)
        if mode in ("queued", "paused"):
            self.button(
                (428, 343, 623, 396),
                "暂停排队" if mode == "queued" else "恢复任务",
                "pause" if mode == "queued" else "resume",
                CARD,
                18,
            )
        elif job:
            self.button((428, 343, 623, 396), "编辑命令", ("draft", cmd), CARD, 18)
        else:
            self.button((428, 343, 623, 396), "列出文件", ("run", "ls"), CARD, 18)
        for i, (title, key) in enumerate(
            [("常用指令", "quick"), ("选择文件", "files"), ("键入命令", "edit")]
        ):
            x = 17 + i * 205
            self.button((x, 405, x + 195, 468), title, key, MINT if i == 2 else CARD, 20)

    def terminal_render(self):
        if not self.item or "mode" not in self.item:
            origin = (self.item or {}).get("back", "首页")
            sid = self.sid or self.call("timeline")["session"]["id"]
            self.item = {"sid": sid, "origin": origin}
            self._term_page("console")
        mode = self.item["mode"]
        if mode == "keyboard":
            return self._term_input()
        if mode == "quick":
            return self._term_grid("本机指令   ·   点选后在后台运行", QUICK)
        if mode == "files":
            files = self._term_request("files", op="list")["files"]
            return self._term_rows(
                [(f["name"], f["size"] + " B", ("pick", f["name"])) for f in files]
            )
        if mode == "file":
            name = self.item["file"]
            quoted = shlex.quote(name)
            cmds = [
                ("显示全文", "cat"),
                ("首十行", "head"),
                ("末十行", "tail"),
                ("统计", "wc"),
                ("摘要校验", "sha256"),
                ("排序", "sort"),
            ]
            ext = name.rsplit(".", 1)[-1]
            if ext in ("py", "json", "csv"):
                cmds.append(("格式检查", "check"))
                cmds.append(
                    {
                        "py": ("算术脚本", "run"),
                        "json": ("格式化", "json"),
                        "csv": ("数据统计", "csv"),
                    }[ext]
                )
            return self._term_grid(name, [(label, op + " " + quoted) for label, op in cmds])
        jobs = [
            j for j in self._term_request("tasks", op="list")["jobs"] if j["kind"] == "terminal"
        ]
        jobs.sort(key=lambda j: int(j["id"]), reverse=True)
        if mode == "history":
            return self._term_rows(
                [
                    (
                        f'#{j["id"]}  $ {j["text"]}',
                        STATE.get(j["state"], "?")
                        + " · "
                        + datetime.fromtimestamp(int(j["due"])).strftime("%m/%d  %H:%M"),
                        ("select", j["id"]),
                    )
                    for j in jobs
                ]
            )
        self._term_console(jobs)

    def terminal_handle(self, key):
        if self.item["mode"] == "keyboard":
            if key == "send":
                state = self.item["keyboard"]
                self._term_send(state["input_text"] + state["pinyin"])
            elif key == "clear":
                self._term_edit("")
            else:
                with self._term_keyboard():
                    ChatUI.edit(self, key)
            return
        if key == "prev":
            self.pos = max(0, self.pos - 1)
        elif key in ("console", "history", "files", "quick"):
            self._term_page(key)
        elif key == "edit":
            self._term_edit("")
        elif key in ("cancel", "pause", "resume"):
            self._term_request("tasks", op=key, id=self.item["job"]["id"])
        elif key == "review":
            job = self.item["job"]
            self.goto("任务")
            self.handle(("job", job))
            self.item["back"] = "终端"
        elif key == "save":
            job = self.item["job"]
            name = f'terminal-{job["id"]}.log'
            self._term_request("files", op="create", name=name, text=job["output"])
            self.banner = "已保存 " + name
        elif isinstance(key, tuple):
            op, arg = key
            if op == "next":
                self.pos = min(self.pos + 1, arg - 1)
            elif op == "select":
                self.item["selected"] = arg
                self._term_page("console")
            elif op == "draft":
                self._term_edit(arg)
            elif op == "run":
                self._term_send(arg)
            elif op == "pick":
                self.item["file"] = arg
                self._term_page("file")
