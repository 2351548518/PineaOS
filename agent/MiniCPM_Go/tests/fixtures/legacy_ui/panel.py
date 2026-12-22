"""640 x 480 touch interface. Same renderer for the board and desktop tests."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import os
import re

FONT = os.environ.get("GO_FONT", "/maixapp/share/font/SourceHanSansCN-Regular.otf")
from chat_ui import ChatUI, BG, CARD, TEXT, MUTE, MINT, GOLD, INK, TINT, TEAL
from pet import Pet
from studio import Studio
from agents_ui import AgentsUI
from community_ui import CommunityUI
from plugins import PluginsUI
from node_ui import NodeUI
from terminal_ui import TerminalUI
from productivity import Productivity
from tools_center import ToolsCenter, gesture_label
import background

MODE = {
    "queued": "待执行",
    "running": "执行中",
    "failed": "失败",
    "done": "完成",
    "review": "待确认",
    "cancelled": "已取消",
    "pc_wait": "待电脑确认",
    "paused": "已暂停",
}
KIND = {
    "chat": "模型任务",
    "app": "打开应用",
    "export": "导出记录",
    "reminder": "提醒",
    "status": "系统检查",
    "inventory": "盘点文件",
    "pc": "电脑任务",
    "file": "文件",
    "user": "提问",
    "assistant": "回答",
    "note": "笔记",
    "error": "异常",
    "result": "结果",
    "usage": "用量",
    "queue": "入队",
    "tool": "工具",
    "voice": "语音",
    "plan": "计划",
    "terminal": "终端",
    "gesture": "屏幕操作",
}
TITLES = {
    "首页": "对话",
    "功能": "全部功能",
    "屏幕操作": "AI 操作",
    "自主操作": "AI 操作",
    "更多": "语音模式",
    "拍照": "拍照分析",
    "输入": "文字输入",
    "键入": "编辑",
    "任务": "本会话任务",
    "后台中心": "后台任务",
}


@lru_cache(20)
def font(size):
    return ImageFont.truetype(FONT, size)


def icon(size=128):
    m = 4
    im = Image.new("RGBA", (128 * m, 128 * m))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, 127 * m, 127 * m), 31 * m, "#102B36")
    for i, h in enumerate((23, 47, 73, 41, 24)):
        x, y = (21 + i * 18) * m, (65 - h / 2) * m
        d.rounded_rectangle((int(x), int(y), int(x + 11 * m), int(y + h * m)), 5 * m, "#88F2C6")
    d.ellipse((91 * m, 23 * m, 106 * m, 38 * m), "#FFD083")
    return im.resize((size, size), Image.Resampling.LANCZOS)


def stamp(n):
    return datetime.fromtimestamp(int(n)).strftime("%m/%d  %H:%M")


class Panel(
    AgentsUI, CommunityUI, NodeUI, PluginsUI, Studio, ChatUI, Productivity, TerminalUI, ToolsCenter
):
    def __init__(self, call, live=None):
        self.live = live
        self.sh = None
        self.sync = None
        self.pet = Pet()
        self.garden = None
        self.background_seconds = 0
        self.sid = None
        self.overlay = self.input_text = self.pinyin = ""
        self._prefilled = False
        self.language = "中"
        self.candidate = self.offset = 0
        self.upper = self.note_mode = False
        self.recents = []
        self.call = call
        self.page, self.pos, self.item = "首页", 0, None
        self.actions = []
        self.apps = {}
        self.audio = None
        self.banner = ""
        self._home_stamp = None
        self._prefetched = None
        self._shortcut_root = None
        self.pending_sequence = self._sequence_origin = None
        self.workspace_job = None

    def text(self, x, y, value, size=23, color=TEXT, width=600):
        value = str(value).replace("\n", " ")
        f = font(size)
        if f.getlength(value) > width:
            lo, hi = 0, len(value)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if f.getlength(value[:mid] + "…") > width:
                    hi = mid - 1
                else:
                    lo = mid
            value = value[:lo] + "…"
        self.d.text((x, y), value, font=f, fill=color, anchor="lm")

    def box(self, xy, key=None, color=CARD, radius=17):
        self.d.rounded_rectangle(xy, radius=radius, fill=color)
        if key is not None:
            self.actions.append((xy, key))

    def button(self, xy, name, key, color=CARD, size=22):
        self.box(xy, key, color)
        x, y, r, b = xy
        w = font(size).getlength(name)
        self.text(
            x + max(8, (r - x - w) / 2),
            (y + b) / 2 - 1,
            name,
            size,
            INK if color in (MINT, GOLD, "#BE433F") else TEXT,
            r - x - 12,
        )

    def goto(self, name, obj=None):
        if self.workspace_job and self.item is self.workspace_job["page"]:
            self.workspace_job["stop"].set()
        if self.garden and name != "探索乐园":
            self.garden.finish(self)
            self.garden = None
        self._home_stamp = None
        self.page, self.item, self.pos = name, obj, 0
        self.overlay = ""
        if name == "首页":
            self.offset = 0
            self._shortcut_root = None

    def _quiet_chat(self):
        return (
            self.page == "首页"
            and not self.overlay
            and not self.banner
            and not self.background_seconds
            and not (self.live and self.live.active)
        )

    def _stamp(self, h):
        # Cache only per-process change markers. Do not retain extra copies of
        # messages, job outputs or attachment paths for the refresh timer.
        def rows(items):
            return tuple((r.get("id"), r.get("state"), hash(repr(r))) for r in items)

        p = self.pet
        badge = (
            (p.mood(self.live), p.level, p.data["skin"], p.data["quiet"], p.data["size"])
            if p.visible()
            else None
        )
        return (
            h["session"]["id"],
            h["session"]["name"],
            h["key"],
            rows(h["jobs"]),
            rows(h["events"]),
            self.offset,
            badge,
        )

    def render(self, *, periodic=False):
        self.background_seconds = background.remaining()
        if self.garden and self.garden.refresh(self):
            return self.im
        error = None
        if periodic and self._home_stamp is not None and self._quiet_chat():
            try:
                data = self.call("timeline")
                self.pet.observe(data)
                if self._stamp(data) == self._home_stamp:
                    return None
                self._prefetched = data
            except (OSError, ValueError, KeyError, RuntimeError) as ex:
                error = ex
        self._home_stamp = None
        self.im = Image.new("RGB", (640, 480), BG)
        self.d = ImageDraw.Draw(self.im)
        self.actions = []
        self.header()
        try:
            if error is not None:
                raise error
            self.content()
        except (OSError, ValueError, KeyError, RuntimeError) as ex:
            self._home_stamp = None
            # Drop partially drawn controls too. Even an offline first launch
            # must leave a visible path back to the desktop.
            self.overlay = ""
            self.actions = []
            self.d.rectangle((0, 0, 639, 479), fill=BG)
            self.header()
            self.text(22, 125, "服务暂时不可用", 28, GOLD)
            self.text(22, 182, str(ex), 19, MUTE)
            self.button((20, 250, 310, 332), "重新连接", "首页", MINT)
            self.button((330, 250, 620, 332), "回到桌面", "home-os")
        finally:
            self._prefetched = None
        if self.banner:
            self.box((12, 305, 628, 379), None, GOLD)
            self.text(30, 341, self.banner, 21, INK, 580)
        return self.im

    @staticmethod
    def width(value, size):
        return font(size).getlength(value)

    def header(self):
        if self.page == "首页":
            return
        title = TITLES.get(self.page, self.page)
        if self.page == self._shortcut_root == "技能库":
            title = "我的收藏"
        obj = self.item if isinstance(self.item, dict) else {}
        parent = obj.get("back")
        if self.page == "键入" and obj.get("source"):
            parent = obj["source"][0]
        if self.page == self._shortcut_root:
            parent = "首页"
        if (
            isinstance(parent, str)
            and parent != self.page
            and parent not in ("首页", "功能", "效率中心")
        ):
            self.text(19, 16, TITLES.get(parent, parent), 15, MUTE, 151)
            self.text(19, 44, title, 22, TEXT, 151)
        else:
            self.text(19, 33, title, 25, TEXT, 152)
        if (
            self.page == "宠物"
            and self.pet.page_mode == "home"
            and not self.background_seconds
            and not (self.live and self.live.active)
        ):
            self.button((151, 9, 384, 58), "探索乐园", "garden:open", MINT, 21)
        if (
            self.page == "扩展中心"
            and not self.background_seconds
            and not (self.live and self.live.active)
        ):
            self.button((192, 9, 384, 58), "进阶工具", "lab:more", TINT, 19)
        if (
            self.page in ("功能", "终端", "固定手势")
            and not self.background_seconds
            and not (self.live and self.live.active)
        ):
            title, key = {
                "功能": ("扩展中心", "lab:home"),
                "终端": ("Linux Shell", "lab:local"),
                "固定手势": ("悬浮读屏", "lab:lens"),
            }[self.page]
            self.button((192, 9, 384, 58), title, key, TINT, 19)
        if self.background_seconds and self.page != "后台中心":
            self.button((222, 9, 385, 58), "结束后台语音", "end-bg", GOLD, 18)
        elif self.live and self.live.active:
            self.button((276, 9, 387, 58), "结束通话", "stop", GOLD, 18)
            self.text(176, 33, "视频中" if self.live.video else "通话中", 17, GOLD, 92)
        self.button((395, 9, 466, 58), "对话", "首页", size=18)
        self.button((474, 9, 545, 58), "桌面", "home-os", TINT, 18)
        self.button((553, 9, 624, 58), "返回", "back", size=18)

    def home(self):
        h = self._prefetched if self._prefetched is not None else self.call("timeline")
        if self.sid != h["session"]["id"]:
            self.sid = h["session"]["id"]
            self.offset = 0
            self.input_text = self.pinyin = ""
            self._prefilled = False
        jobs = h["jobs"]
        v = self.live
        active = bool(v and v.active)
        self.toolbar(h)
        self.pet.badge(self, h)
        items = h["events"][:]
        if active and v.draft:
            items.insert(0, {"kind": "draft", "text": v.draft[-90:]})
        y = 367
        review = jobs and jobs[0]["state"] == "review"
        if review:
            job = jobs[0]
            self.box((18, 308, 622, 370), ("job", job), "#FFEAC7")
            self.text(34, 339, "待确认   " + self.label(job), 20, "#763F0A", 450)
            self.text(504, 339, "查看", 20, GOLD)
            self.glyph("arrow", 591, 340, GOLD, 21)
            y = 297
        elif jobs:
            self.box((18, 320, 622, 369), ("job", jobs[0]), CARD)
            self.glyph("tasks", 43, 344, MINT, 23)
            self.text(
                66,
                344,
                MODE.get(jobs[0]["state"], "任务") + "   " + self.label(jobs[0]),
                18,
                MUTE,
                502,
            )
            self.glyph("arrow", 592, 344, MUTE, 19)
            y = 311
        if not items and not jobs:
            if active:
                self.glyph("go", 320, 186, MINT, 81)
                msg = "静音" if v.muted else v.status
                self.text(320 - int(self.width(msg, 26) / 2), 267, msg, 26, TEXT)
                hint = (
                    "摄像头已开启"
                    if v.video
                    else "等待模型连接"
                    if v.status != "请说话"
                    else "试着说，看看内存和剩余存储"
                )
                self.text(320 - int(self.width(hint, 18) / 2), 316, hint, 18, MUTE)
            else:
                self.suggestions()
        self.offset = min(self.offset, max(0, len(items) - 1))
        if self.offset:
            self.button((459, 85, 619, 125), "回到最新", "latest", TINT, 17)
        for row in items[self.offset :]:
            k = row["kind"]
            user = k == "user"
            primary = k in ("assistant", "draft", "user")
            raw = " ".join(row["text"].split())[:165]
            lines = []
            for _ in range(3 if primary and y > 289 else 2 if primary else 1):
                if self.width(raw, 21) <= 482 or not primary:
                    lines.append(raw)
                    break
                lo, hi = 1, min(72, len(raw))
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if self.width(raw[:mid], 21) > 474:
                        hi = mid - 1
                    else:
                        lo = mid
                lines.append(raw[:lo])
                raw = raw[lo:]
            else:
                if raw:
                    lines[-1] = lines[-1][:-1] + "…"
            height = 25 + 28 * len(lines) if primary else 42
            top = y - height
            if top < (129 if self.offset else 92):
                break
            key = ("event", row) if k != "draft" else None
            if user:
                left = max(65, 586 - int(max(self.width(line, 21) for line in lines)))
                self.box((left, top, 621, y), key, TINT, 19)
                x = left + 16
            elif primary:
                self.target(38, top + 25, "go", key, 42, CARD, MINT, 24)
                self.box((71, top, 602, y), key, CARD, 18)
                x = 88
            else:
                self.glyph("note" if k == "note" else "check", 40, top + 22, MINT, 21)
                self.box((68, top, 611, y), key, "#E9EFF5", 13)
                self.text(83, top + 21, KIND.get(k, k), 17, GOLD if k == "error" else MUTE, 68)
                self.text(164, top + 21, raw, 17, MUTE, 425)
                y = top - 9
                continue
            for j, line in enumerate(lines):
                self.text(x, top + 25 + j * 28, line, 21, TEAL if user else TEXT, 486)
            y = top - 9
        self.composer(active, v)
        if self.overlay == "drawer":
            self.drawer()
        elif self.overlay == "quick":
            self.quick_panel()
        elif self.overlay == "attach":
            self.attach_sheet()
        if self._quiet_chat():
            self._home_stamp = self._stamp(h)

    def swipe(self, dx, dy):
        if self.overlay:
            if (
                self.overlay == "drawer"
                and dx < -50
                or self.overlay == "quick"
                and dx > 50
                or self.overlay == "attach"
                and dy > 50
            ):
                self.overlay = ""
            return
        if self.page == "首页":
            if abs(dx) > 80 and abs(dx) > abs(dy):
                self.handle("drawer" if dx > 0 else "quick-panel")
            elif abs(dy) > 40:
                self.offset = max(0, self.offset + (1 if dy > 0 else -1) * max(1, abs(dy) // 75))
        elif self.page not in ("输入", "预览") and abs(dy) > 48:
            if dy > 0:
                self.pos = max(0, self.pos - 1)
            else:
                for _, k in self.actions:
                    if isinstance(k, tuple) and k[0] == "next":
                        self.handle(k)
                        break

    def content(self):
        page = self.page
        if page in ("记忆", "Agent 技能"):
            memory = page == "记忆"
            self.text(
                23,
                95,
                "记忆按会话保存，只共享你选中的内容。"
                if memory
                else "启用的技能可发给模型。脚本和授权声明不会自动执行。",
                19,
                MUTE,
                594,
            )
            rows = (
                [
                    ("查看记忆", "查看记忆"),
                    ("新增记忆", "记住："),
                    ("导入文档", "导入 CLAUDE.md"),
                    ("允许模型使用", "允许模型使用第 1 条记忆"),
                    ("取消共享", "取消共享第 1 条记忆"),
                    ("忘记一条", "忘记第 1 条记忆"),
                    ("开启记忆", "开启记忆"),
                    ("关闭记忆", "关闭记忆"),
                ]
                if memory
                else [
                    ("列出技能", "列出技能"),
                    ("调用技能", "/board-status "),
                    ("导入技能", "导入 SKILL.md"),
                    ("查看说明", "查看技能 screen"),
                    ("启用技能", "启用技能 "),
                    ("禁用技能", "禁用技能 "),
                    ("导入 ZIP", "导入技能 demo.zip"),
                    ("查看参考", "查看参考 "),
                    ("删除技能", "删除技能 "),
                    ("查看内置", "查看技能 workspace"),
                    ("开启技能模块", "开启技能"),
                    ("关闭技能模块", "关闭技能"),
                ]
            )
            for i, (label, text) in enumerate(rows):
                cols = 2 if memory else 3
                step = 307 if memory else 204
                x, y = 18 + i % cols * step, 120 + i // cols * 73
                self.button(
                    (x, y, x + step - 10, y + 63),
                    label,
                    ("guide", text),
                    TINT if i < 2 else CARD,
                    21,
                )
            self.text(
                22,
                441,
                "支持 CLAUDE.md、AGENTS.md 和 MEMORY.md"
                if memory
                else "用 /技能名 参数 调用。可先编辑指令，再发送。",
                18,
                MUTE,
                598,
            )
            return
        if (
            self.agents_content()
            or self.community_content()
            or self.node_content()
            or self.plugins_content()
            or self.studio_content()
        ):
            return
        if page == "探索乐园":
            return self.garden.draw(self)
        if page == "宠物":
            return self.pet.page(self)
        if page == "终端":
            return self.terminal_render()
        if self.productivity_content():
            return
        if self.center_content():
            return
        if page == "首页":
            return self.home()
        if page == "输入":
            return self.input_page()
        if page == "工作区":
            for i, n in enumerate(("文件", "记录", "任务", "应用", "会话", "快捷")):
                x, y = 18 + i % 2 * 307, 81 + i // 2 * 131
                self.button((x, y, x + 296, y + 118), n, n, size=25)
            return
        if page == "更多":
            for i, (name, des, key) in enumerate(
                [
                    ("工具语音  ·  MiniCPM-o 5", "开麦，支持查询、笔记和任务", "voice"),
                    ("轻聊  ·  MiniCPM-o 4.5", "开麦，只聊天，不调用工具", "casual"),
                    ("视频通话  ·  MiniCPM-o 5", "开启摄像头和麦克风，持续上传画面", "video"),
                    ("从这里建立分支", "复制最近对话，独立管理文件与任务", "fork"),
                ]
            ):
                y = 76 + 88 * i
                self.box((18, y, 622, y + 80), key)
                self.text(36, y + 24, name, 22)
                self.text(36, y + 56, des, 18, GOLD if key == "video" else MUTE)
            self.text(24, 453, "实时模式按用量计费，结束后释放音视频设备", 17, MUTE)
            return
        if page == "拍照":
            for i, (title, desc, key) in enumerate(
                [
                    ("快速看图", "MiniCPM-V 4.7 · 1B", "fast"),
                    ("复杂图表", "MiniCPM-V 4.7 · 35B", "deep"),
                    ("文档转 Markdown", "MiniCPM-OCR 1.0", "ocr"),
                    ("文字识别并核验", "OCR 1.0 + Jev · 单段文字", "verify"),
                ]
            ):
                x, y = 18 + i % 2 * 308, 100 + i // 2 * 147
                self.box((x, y, x + 295, y + 135), "capture:" + key)
                self.text(x + 17, y + 48, title, 24)
                self.text(x + 17, y + 96, desc, 18, MUTE, 267)
            self.text(24, 429, "点选后拍摄一张，预览确认后才会发给 MAP", 19, GOLD)
            return
        if page == "预览":
            self.im.paste(self.item["preview"], (120, 72))
            self.button((18, 393, 122, 467), "取消", "首页")
            self.button((130, 393, 238, 467), "重拍", "capture:" + self.item["mode"])
            if self.item["mode"] in ("fast", "deep"):
                self.button(
                    (246, 393, 387, 467), "改问题" if self.item.get("question") else "提问题", "ask"
                )
            self.button((395, 393, 622, 467), "发送给 MAP", "submit", MINT)
            return
        if page == "快捷":
            for i, (label, kind) in enumerate(
                [
                    ("检查系统", "status"),
                    ("盘点文件", "inventory"),
                    ("导出记录", "export"),
                    ("五分钟提醒", "reminder"),
                    ("电脑状态", "pc"),
                    ("文件列表 · 电脑", "pc_files"),
                    ("Git 状态 · 电脑", "pc_git"),
                    ("语法检查 · 电脑", "pc_build"),
                ]
            ):
                x, y = 18 + i % 2 * 307, 84 + i // 2 * 97
                self.button((x, y, x + 294, y + 84), label, ("quick", kind))
            return
        if page == "详情":
            return self.detail()
        if page == "任务":
            rows = [
                (self.label(j), MODE.get(j["state"], "?") + "   ·   " + stamp(j["due"]), ("job", j))
                for j in self.call("tasks")["jobs"]
            ]
        elif page == "会话":
            rows = [
                (s["name"], "当前" if s["active"] == "1" else "切换工作区", ("session", s["id"]))
                for s in self.call("sessions")["sessions"]
            ]
        elif page == "文件":
            rows = [
                (f["name"], f["size"] + " B", ("file", f["name"]))
                for f in self.call("files")["files"]
            ]
        elif page == "记录":
            rows = [
                (e["text"], KIND.get(e["kind"], "其他") + "   ·   " + stamp(e["ts"]), ("event", e))
                for e in self.call("history")["events"]
            ]
        else:
            rows = [(v, k, ("open", k)) for k, v in self.apps.items()]
        self.pos = max(0, min(self.pos, max(0, (len(rows) - 1) // 4)))
        for i, (title, hint, key) in enumerate(rows[self.pos * 4 : self.pos * 4 + 4]):
            y = 75 + i * 81
            self.box((18, y, 622, y + 74), key)
            self.text(34, y + 22, title, 22, TEXT, 568)
            self.text(34, y + 54, hint, 17, MUTE, 568)
        if not rows:
            self.text(28, 148, "这里还没有" + page, 28, TEXT)
            example = {
                "任务": "两分钟后提醒我喝水",
                "文件": "创建清单.md，写入测试项目",
                "记录": "记一条笔记，周五做演示",
            }
            self.text(28, 204, "试着说  “" + example.get(page, "看看工作区") + "”", 20, MUTE, 586)
        self.pager(max(1, (len(rows) + 3) // 4), page == "会话")
        if page == "文件":
            self.button((201, 403, 439, 467), "新建文件", "center:create", MINT)

    def label(self, j):
        detail = self.apps.get(j["text"], j["text"])
        if str(j.get("verify")) in ("4", "5"):
            marker = (
                "待回答"
                if j.get("state") == "paused" and "继续任务 " in j.get("output", "")
                else ("本机" if str(j["verify"]) == "4" else "助手")
            )
            goal = j["text"].startswith("agent-goal ")
            if goal and marker == "本机":
                marker = "助手"
            return (
                "#"
                + str(j["id"])
                + "  "
                + marker
                + " · "
                + j["text"].removeprefix("agent-goal ").split("\n#skill:")[0]
            )
        if str(j.get("verify")) == "3":
            import json

            try:
                return "#" + j["id"] + "  " + json.loads(j["text"])["name"] + " · 智能体"
            except (KeyError, TypeError, ValueError):
                return "智能体任务"
        if str(j.get("verify")) == "2":
            import json

            try:
                spec = json.loads(j["text"])
                return "#" + j["id"] + "  " + spec["name"] + " · " + spec["input"]
            except (KeyError, TypeError, ValueError):
                return "扩展任务"
        if j["kind"] == "gesture":
            detail = gesture_label(j["text"])
        if j["kind"] == "file":
            import json

            detail = json.loads(j["text"])["name"]
        return "#" + j["id"] + "   " + KIND.get(j["kind"], j["kind"]) + "  " + detail

    def pager(self, pages, create=False):
        self.button((18, 403, 194, 467), "上一页", "prev")
        self.button((446, 403, 622, 467), "下一页", ("next", pages))
        if create:
            self.button((206, 403, 434, 467), "新会话", "new", MINT)
        else:
            self.text(282, 433, f"{self.pos + 1} / {pages}", 20, MUTE)

    def detail(self):
        obj = self.item
        j = obj.get("job", {})
        self.text(22, 93, obj["title"], 23, GOLD, 594)
        per = 6 if obj.get("button") else 8
        if "_wrap" not in obj:
            obj["_wrap"] = ([], list(reversed(obj["body"].splitlines())))
        lines, remainder = obj["_wrap"]
        while remainder and len(lines) < (self.pos + 1) * per + 1:
            paragraph = remainder.pop()
            hi = min(58, len(paragraph))
            if font(22).getlength(paragraph[:hi]) > 584:
                lo = 1
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if font(22).getlength(paragraph[:mid]) > 584:
                        hi = mid - 1
                    else:
                        lo = mid
            lines.append(paragraph[:hi])
            if paragraph[hi:]:
                remainder.append(paragraph[hi:])
        pages = max(1, (len(lines) + per - 1) // per)
        for i, line in enumerate(lines[self.pos * per : self.pos * per + per]):
            self.text(23, 135 + 32 * i, line, 22)
        if obj.get("button"):
            if obj.get("visual"):
                obj["at_end"] = not remainder and self.pos == pages - 1
            if obj.get("visual") and not obj["at_end"]:
                self.button((18, 327, 414, 392), "继续核对", ("next", pages), MINT, 21)
            else:
                self.button((18, 327, 414, 392), obj["button"], obj["action"], MINT, 21)
            self.button(
                (426, 327, 622, 392),
                obj.get("alt", "拒绝" if j.get("state") == "review" else "返回"),
                obj.get(
                    "alt_action", ("cancel", j["id"]) if j.get("state") == "review" else "back"
                ),
            )
        self.pager(pages)
        if remainder:
            self.button((201, 403, 439, 467), f"第 {self.pos + 1} 页", "noop", BG, 19)

    def tap(self, x, y):
        if self.banner:
            self.banner = ""
            if 305 <= y <= 379:
                return
        for (l, t, r, b), key in reversed(self.actions):
            if l <= x <= r and t <= y <= b:
                return self.handle(key)

    @staticmethod
    def _screen_goal(text):
        from harness import screen_goal

        return screen_goal(text)

    def _work_skills(self):
        # Quick access shows only user-saved material. Keep the manual
        # productivity editor and the separate Agent skills manager intact.
        if self._shortcut_root != "技能库":
            return super()._work_skills()
        from productivity import action, database

        self.button((18, 73, 310, 125), "＋ 自定义", action("new_prompt"), MINT, 20)
        self.button((321, 73, 622, 125), "收藏上次提问", action("save_last"), CARD, 20)
        with database() as db:
            saved = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM prompts WHERE sid=? ORDER BY id DESC", (self.sid,)
                )
            ]
        if not saved:
            self.text(22, 189, "还没有收藏的提问", 22, MUTE)
        self._work_rows([(s["title"], s["text"], action("skill", s)) for s in saved])

    def _work_prefill(self, text, fresh=False):
        super()._work_prefill(text, fresh)
        self._prefilled = True

    def native_plan(self, plan, confirmed=False, *, kind="local", prefilled=False):
        import time
        from harness import execution_mode

        if self.live and self.live.active:
            raise ValueError("请先结束通话")
        if not plan or kind not in ("local", "ask", "goal"):
            raise ValueError("请输入任务内容")
        sid = str(self.sid)
        if not sid.isdecimal():
            raise ValueError("请先选择会话")
        goal = kind == "goal"
        if kind == "local" and plan.startswith("agent-goal "):
            raise ValueError("请直接输入目标")
        wire = "agent-goal " + plan if goal else plan
        if len(wire.encode()) > 12000 or "\0" in wire:
            raise ValueError("内容过长或包含无效字符")
        mode = execution_mode(sid)
        if not confirmed and (mode != "full" or prefilled):
            self.goto(
                "详情",
                dict(
                    title="确认发送并执行 · 可能消耗积分" if kind != "local" else "确认本机任务",
                    body=plan,
                    back="首页",
                    local=plan,
                    sid=sid,
                    kind=kind,
                    mode=mode,
                    stamp=time.monotonic(),
                    visual=True,
                    button="确认发送" if kind != "local" else "在板上执行",
                    action="confirm-native",
                    alt="取消",
                ),
            )
            return
        job = self.call("agent", op="ask" if kind == "ask" else "local", text=wire, _sid=sid)
        self.banner = "已提交任务 #" + str(job["id"]) + " · 任务页查看进度"
        if (goal and self._screen_goal(plan)) or (
            kind == "local" and ("屏幕 " in plan or "若 " in plan)
        ):
            return "home-os"

    def submit_chat(self, text):
        # Only the user's own composer can issue a direct command. Never
        # expand imported content or a saved draft as a local control prefix.
        from harness import direct_app, _target
        import agent_context as ctx

        if self._prefilled:
            return self.native_plan(text, kind="goal", prefilled=True)
        if text.startswith(("本机任务 ", "联动任务 ")):
            return self.native_plan(text[5:].strip())
        if text.startswith("继续任务 "):
            parts = text.split(None, 2)
            if len(parts) != 3 or not parts[1].isdecimal():
                raise ValueError("请输入任务编号和回答")
            before = self.call("tasks", op="get", id=parts[1], _sid=str(self.sid))
            self.call("agent", op="reply", id=parts[1], text=parts[2], _sid=str(self.sid))
            self.banner = "已继续任务 #" + parts[1]
            prior = before.get("text", "")
            if str(before.get("verify")) == "4":
                if prior.startswith("agent-goal "):
                    if self._screen_goal(prior[11:]):
                        return "home-os"
                elif "屏幕 " in prior or "若 " in prior:
                    return "home-os"
            return
        if text == "查看执行日志":
            return self._dispatch("agent-log")
        if text.startswith("原生助手 "):
            return self.native_plan(text[5:].strip(), kind="ask")
        if text in ("/memory", "/skills"):
            self.goto("记忆" if text == "/memory" else "Agent 技能")
            return
        from agent_memory import import_document

        answer = import_document(ctx.DATA, self.sid, text, self.call)
        if answer is None:
            answer = ctx.local_command(self.sid, text, self.call)
        if answer is not None:
            section = (
                "Agent 技能"
                if "技能" in text or "SKILL.md" in text.upper() or "查看参考" in text
                else "记忆"
            )
            self.goto("详情", dict(title=section, body=answer, back=section, local=True))
            return
        if text.startswith("/"):
            selected = ctx.slash(self.sid, text)
            if not selected:
                raise ValueError("请输入已启用的技能名")
            from agent_store import queue_guide

            queue_guide(ctx.DATA, self.sid, selected, self.call)
            self.banner = "已提交技能 · " + selected["name"]
            return
        # Narrow manual shortcuts are kept offline. Mixed goals, media and
        # free-form messages are submitted intact, never split into commands.
        if re.search(
            r"\.(?:jpe?g|png|webp|pcm|wav|mp3|mp4)|图片|音频|视频|语音文件|"
            r"写(?:一段)?(?:程序|代码)|编程|计算|算出|根据|如果(?!我说)|否则|若|核验|判断|[;\n；]",
            text,
            re.I,
        ):
            return self.native_plan(text, kind="goal")
        if (
            re.search(r"点击|读屏|屏幕操作|操作屏幕|查看屏幕|看看屏幕|切换|操作", text)
            and not _target(text)
            and text != "跑分切换模式"
            and self._screen_goal(text)
        ):
            return self.native_plan(text, kind="goal")
        if (
            re.search(r"提醒|定时|计时|每天|周期", text)
            and not re.search(r"然后|接着|之后|并且|再用|终端|读屏|跑分", text)
        ) or re.fullmatch(r"(?:创建|新建) +[\w-]+\.(?:txt|md|log|csv)", text):
            # Scheduling and drafting an empty file from its name are legacy tools.
            from harness import register_chat

            queued = self.call(
                "tasks", op="add", kind="chat", model="auto", text=text, _sid=self.sid
            )
            if queued and queued.get("id"):
                try:
                    register_chat(self.sid, queued["id"], text)
                except (OSError, ValueError):
                    self.banner = "已提交，本次工具操作需确认"
            return
        if re.match(
            r"^(?:请(?:帮我)?|帮我)?\s*(?:在(?:当前)?工作区[中里]?\s*)?"
            r"(?:新建|创建|追加|读取|(?:在)?终端|执行|运行命令)",
            text,
        ) and not re.search(
            r"然后|接着|再|同时|之后|并|随后|设置|亮度|跑分|宠物|桌面|读屏|[，,]", text
        ):
            from workspace_run import parse

            if parse(text):
                return self.start_local(text)
        from sequence import parse_sequence

        manual = parse_sequence(text)
        if (
            text == "跑分切换模式"
            or (manual and ("camera" in manual or any(x.startswith("brightness:") for x in manual)))
            or (
                not re.search(
                    r"然后|接着|再|之后|终端|读取|写入|查看|保存|创建|亮度|换模式|读屏|[，,]", text
                )
                and (_target(text) or "姿态" in text)
            )
        ):
            handoff = direct_app(self.sid, text, self.call, self.apps)
            if handoff:
                if handoff.get("sequence"):
                    return self.start_sequence(handoff["sequence"])
                if handoff.get("preset"):
                    self.gesture_review(handoff["preset"])
                    return self.center_action("go")
                if not handoff.get("launch"):
                    self.banner = handoff["message"]
                return handoff.get("launch")
        if re.search("相机|camera", text, re.I) and not (
            self._screen_goal(text) and re.search(r"读屏|查看屏幕|点击|切换|操作屏幕", text)
        ):
            # Keep ambiguous sensor requests on the camera-aware worker with
            # no action grant. Only an exact manual handoff can launch it.
            self.call("tasks", op="add", kind="chat", model="auto", text=text, _sid=self.sid)
            return
        return self.native_plan(text, kind="goal")

    def start_local(self, text, confirmed=False):
        import threading, time
        from workspace_run import describe, parse, run
        from harness import execution_mode

        if self.workspace_job:
            raise ValueError("上次任务仍在结束中")
        if self.live and self.live.active:
            raise ValueError("请先结束通话")
        sid = str(self.sid)
        if not sid.isdecimal():
            raise ValueError("请先选择工作区")
        plan = describe(parse(text))
        if not plan:
            raise ValueError("本地命令不完整")
        if not confirmed and execution_mode(sid) == "ask":
            self.goto(
                "详情",
                dict(
                    title="确认工作区任务",
                    body=plan,
                    back="首页",
                    local=text,
                    sid=sid,
                    stamp=time.monotonic(),
                    visual=True,
                    button="在板上执行",
                    action="confirm-local",
                    alt="取消",
                ),
            )
            return
        obj = dict(
            title="正在本机执行",
            body=plan,
            back="首页",
            local=True,
            button="停止后续步骤",
            action="back",
        )
        self.goto("详情", obj)
        stop = threading.Event()
        job = dict(page=obj, stop=stop)

        def execute():
            try:
                job["result"] = (
                    "本机执行结果",
                    run(sid, text, self.call, confirmed=confirmed, cancelled=stop.is_set),
                )
            except (ValueError, OSError) as exc:
                job["result"] = ("操作已停止", str(exc))
            except Exception:
                job["result"] = ("操作已停止", "结果未知，请核对工作区。未自动重试。")

        thread = threading.Thread(target=execute, name="go-local", daemon=True)
        thread.start()
        self.workspace_job = job

    def poll_local(self):
        job = self.workspace_job
        if not job or "result" not in job:
            return False
        self.workspace_job = None
        if self.item is not job["page"] or job["stop"].is_set():
            return False
        title, body = job["result"]
        self.goto("详情", dict(title=title, body=body, back="首页", local=True))
        return True

    def start_sequence(self, steps):
        """Use one permission decision for the complete immutable plan."""
        import time
        from harness import check_sequence, execution_mode
        from sequence import describe_sequence

        self.pending_sequence = self._sequence_origin = None
        steps = check_sequence(steps, self.sid, self.call)
        if execution_mode(self.sid) == "ask":
            self.goto(
                "详情",
                dict(
                    title="确认连续操作",
                    body=describe_sequence(steps),
                    sid=str(self.sid),
                    sequence=steps,
                    stamp=time.monotonic(),
                    back="首页",
                    button="执行这组操作",
                    action="confirm-sequence",
                    alt="取消",
                    alt_action="back",
                ),
            )
            return
        return self._prepare_sequence(steps, "full")

    def _prepare_sequence(self, steps, mode):
        import time
        from sequence import validate_sequence

        self.pending_sequence = validate_sequence(steps)
        self._sequence_origin = (str(self.sid), mode, time.monotonic(), tuple(steps))
        return "run-sequence"

    def take_sequence(self):
        """Consume once, even on cancellation, session change or failed verification."""
        import time
        from harness import check_sequence, execution_mode

        steps, origin = self.pending_sequence, self._sequence_origin
        self.pending_sequence = self._sequence_origin = None
        if not steps or not origin:
            raise ValueError("没有待执行的连续操作")
        sid, mode, stamp, approved = origin
        if (
            str(self.sid) != sid
            or time.monotonic() - stamp > 8
            or tuple(steps) != approved
            or execution_mode(sid) != mode
        ):
            raise ValueError("会话、权限或操作已变化，请重新发出指令")
        return check_sequence(steps, sid, self.call)

    def nav_back(self):
        """System back closes the topmost surface before leaving the app."""
        if self.banner:
            self.banner = ""
            return
        if self.overlay:
            self.overlay = ""
            return
        if self.page == "首页":
            return "home-os"
        return self.handle("back")

    def handle(self, key):
        if key == "noop":
            return
        if key == "home-os":
            return key
        if key == "back":
            if self.overlay:
                self.overlay = ""
                return
            if self.page == "宠物" and self.pet.page_mode != "home":
                return self.pet.handle(
                    self, "pet:finish" if self.pet.page_mode == "game" else "pet:home"
                )
            if self.page == "终端" and (self.item or {}).get("mode", "console") != "console":
                return self._term_page("console")
            if self.page == self._shortcut_root:
                self.goto("首页")
                return
        # A shortcut starts a branch at chat. Remember only the root page name,
        # never the input buffers, screenshots or nested editor state. Subpages
        # keep their own back handlers to restore drafts and pending approvals.
        direct = (
            self.page == "首页"
            and isinstance(key, str)
            and (self.overlay == "quick" or key in ("后台中心", "屏幕操作"))
        )
        result = self._dispatch(key)
        if direct and self.page != "首页":
            self._shortcut_root = self.page
        return result

    def _dispatch(self, key):
        if key == "agent-log":
            if self.live and self.live.active:
                raise ValueError("请先结束通话")
            report = self.call("agent", op="log", _sid=str(self.sid))
            self.goto(
                "详情", dict(title="本会话执行日志", body=report["text"], back="任务", local=True)
            )
            return
        if key in ("context:memory", "context:skills"):
            self.goto("记忆" if key == "context:memory" else "Agent 技能")
            return
        if isinstance(key, tuple) and key[0] == "guide":
            if self.live and self.live.active:
                raise ValueError("请先结束通话")
            cmd = key[1]
            if cmd in ("查看记忆", "列出技能"):
                return self.submit_chat(cmd)
            self.note_mode = False
            self._prefilled = False
            self.input_text, self.pinyin = cmd, ""
            self.goto("输入", {"back": self.page})
            return
        if key == "confirm-native":
            import time
            from harness import execution_mode

            obj = self.item or {}
            if (
                self.page != "详情"
                or obj.get("action") != "confirm-native"
                or not obj.get("at_end")
                or obj.get("sid") != str(self.sid)
                or execution_mode(self.sid) != obj.get("mode")
                or time.monotonic() - obj["stamp"] > 120
                or obj.get("local") != obj["body"]
            ):
                raise ValueError("确认已过期，请重新发出指令")
            obj["action"] = "noop"
            launch = self.native_plan(obj["local"], True, kind=obj["kind"])
            self.goto("首页" if obj["kind"] == "goal" else "任务")
            return launch
        if key == "confirm-local":
            import time
            from harness import execution_mode
            from workspace_run import describe, parse

            obj = self.item or {}
            if (
                self.page != "详情"
                or obj.get("action") != "confirm-local"
                or not obj.get("at_end")
                or obj.get("sid") != str(self.sid)
                or execution_mode(self.sid) != "ask"
                or time.monotonic() - obj["stamp"] > 120
                or describe(parse(obj["local"])) != obj["body"]
            ):
                raise ValueError("确认已过期，请重新发出指令")
            return self.start_local(obj["local"], True)
        if key == "confirm-sequence":
            import time
            from harness import execution_mode
            from sequence import describe_sequence

            obj = self.item or {}
            if (
                self.page != "详情"
                or obj.get("action") != "confirm-sequence"
                or not obj.get("sequence")
                or str(self.sid) != obj["sid"]
                or describe_sequence(obj["sequence"]) != obj.get("body")
                or time.monotonic() - obj["stamp"] > 120
                or execution_mode(self.sid) != "ask"
            ):
                raise ValueError("确认已过期，请重新发出指令")
            self.goto("首页")
            return self._prepare_sequence(obj["sequence"], "ask")
        if key == "execution-mode":
            from harness import execution_mode, set_execution_mode

            if self.live and self.live.active:
                raise ValueError("请结束本次语音后调整权限")
            if not self.sid:
                raise ValueError("请先选择会话")
            direct = execution_mode(self.sid) == "full"
            set_execution_mode(self.sid, "ask" if direct else "full")
            self.banner = "本会话执行前逐项确认" if direct else "本会话完全权限 · 明确指令直接执行"
            return
        self.overlay = ""
        if key == "garden:open":
            from pet_lab import Lab

            self.garden = Lab()
            self.goto("探索乐园")
            return
        if self.garden and key not in ("end-bg", "stop", "exit"):
            return self.garden.handle(self, key)
        if self.page != "键入" and (
            self.agents_handle(key)
            or self.community_handle(key)
            or self.node_handle(key)
            or self.plugins_handle(key)
        ):
            return
        if self.studio_handle(key):
            return
        if key in ("start-bg", "end-bg"):
            return key
        if isinstance(key, str) and key.startswith("pet:"):
            return self.pet.handle(self, key)
        if self.page == "终端" and key not in ("首页", "back", "stop", "exit"):
            return self.terminal_handle(key)
        if self.productivity_handle(key):
            return
        if isinstance(key, str) and key.startswith("center:"):
            return self.center_action(key[7:])
        if key in ("功能", "后台中心", "屏幕操作", "固定手势", "终端"):
            self.goto(key, {"back": "功能" if key != "功能" else "首页"})
            return
        if key == "dismiss":
            return
        if key == "latest":
            self.offset = 0
            return
        if key == "drawer":
            self.recents = self.call("sessions")["sessions"]
            self.overlay = "drawer"
            return
        if key == "quick-panel":
            self.overlay = "quick"
            return
        if key == "attach":
            self.overlay = "attach"
            return
        if key == "metrics":
            m = self.call("info")
            minutes = int(m["uptime_s"]) // 60
            body = f'可用内存  {m["available_mib"]} / {m["total_mib"]} MiB\n剩余存储  {int(m["disk_free_mib"]) / 1024:.2f} GiB\n已运行  {minutes // 60} 小时 {minutes % 60} 分钟'
            self.goto("详情", dict(title="板子状态", body=body, back="首页"))
            return
        if key == "ask":
            photo = self.item
            self.goto("输入", {"photo": photo, "draft": self.input_text})
            self.pinyin = ""
            self.input_text = photo.get("question", "")
            return
        if self.page == "输入" and self.item and "photo" in self.item:
            if key in ("back", "首页", "send"):
                if key == "send":
                    self.item["photo"]["question"] = (self.input_text + self.pinyin).strip()
                self.input_text = self.item["draft"]
                self.pinyin = ""
                self.goto(
                    "预览" if key != "首页" else "首页",
                    self.item["photo"] if key != "首页" else None,
                )
                return
        if key in ("compose", "compose_note"):
            if self.live and self.live.active:
                raise ValueError("请先结束通话")
            self.note_mode = key == "compose_note"
            self.goto("输入")
            return
        if self.page == "输入" and key not in ("首页", "back", "exit"):
            return self.edit(key)
        if key == "exit":
            return "exit"
        if isinstance(key, str) and (
            key in ("voice", "stop", "mute", "interrupt", "casual", "video", "submit")
            or key.startswith("capture:")
        ):
            return key
        if self.live and self.live.active and key in ("fork", "更多"):
            raise ValueError("请先结束通话")
        if key == "fork":
            self.call(
                "sessions", op="fork", _sid=self.sid, name=datetime.now().strftime("分支 %m%d-%H%M")
            )
            self.goto("首页")
            return
        if (
            self.live
            and self.live.active
            and (
                key in ("会话", "工作区", "new")
                or (isinstance(key, tuple) and key[0] in ("session", "quote"))
            )
        ):
            raise ValueError("请先结束通话再切换会话或输入")
        if key == "back":
            self.goto((self.item or {}).get("back", "首页"))
            return
        if key == "refresh":
            return
        if key == "prev":
            self.pos = max(0, self.pos - 1)
            return
        if key == "new":
            self.call("sessions", op="new", name=datetime.now().strftime("会话 %m%d-%H%M%S"))
            self.goto("首页")
            return
        if isinstance(key, str):
            self.goto(key)
            return
        op, a = key
        if op == "next":
            self.pos = min(self.pos + 1, a - 1)
        if op == "open" and a in self.apps:
            from harness import execution_mode

            if execution_mode(self.sid) == "full":
                return a
            self.goto(
                "详情",
                dict(
                    title="离开 MiniCPM Go",
                    body="切换到 " + self.apps[a] + " 后，后台任务会继续执行。",
                    back="应用",
                    button="确认打开 " + self.apps[a],
                    action=("launch", a),
                ),
            )
        if op == "launch" and a in self.apps:
            return a
        if op == "quick":
            if a.startswith("pc_"):
                self.call("tasks", op="add", kind="pc", text=a[3:])
                self.goto("任务")
                return
            args = {"reminder": {"text": "五分钟到了", "delay": 300}, "pc": {"text": "status"}}
            self.call("tasks", op="add", kind=a, **args.get(a, {}))
            self.goto("任务")
        if op == "session":
            self.call("sessions", op="switch", id=a)
            self.goto("首页")
        if op == "file":
            res = self.call("files", op="read", name=a, _sid=self.sid)
            entry = dict(
                title=a, body=res["text"], back="文件", button="管理文件", action="center:file"
            )
            if int(res["size"]) < 11000:
                entry.update(alt="引用", alt_action=("quote", entry["body"]))
            self.goto("详情", entry)
        if op == "quote":
            if len(a.encode()) > 11000:
                raise ValueError("文件过大，请先截取片段")
            self._prefilled = True
            self.input_text = self.item["title"] + "\n" + a + "\n"
            self.note_mode = False
            self.goto("输入")
        if op == "event":
            if self.page == "首页" and len(a["text"]) >= 1600:
                a = next((e for e in self.call("history")["events"] if e["id"] == a["id"]), a)
            entry = dict(
                title=KIND.get(a["kind"], "记录"),
                body=a["text"],
                back=self.page,
                button="另存为文件",
                action="center:export",
            )
            if len(a["text"].encode()) < 11000:
                entry.update(alt="引用", alt_action=("quote", a["text"]))
            if a["kind"] in ("assistant", "note") and len(a["text"].encode()) <= 1600:
                entry.update(
                    button="朗读 · 消耗积分",
                    action=("tts", a["text"]),
                    alt="更多",
                    alt_action="center:message",
                )
            elif (
                a["kind"] in ("user", "voice", "assistant", "note")
                and len(a["text"].encode()) <= 11000
            ):
                entry.update(alt="更多", alt_action="center:message")
            self.goto("详情", entry)
        if op == "tts":
            self.call("tasks", op="add", kind="chat", model="VoxCPM2", text=a)
            self.goto("任务")
        if op == "play":
            return "wav:" + a
        if op == "job":
            j = self.call("tasks", op="get", id=a["id"])
            if j["kind"] == "gesture" and j["state"] == "review":
                return self.gesture_review(j["text"], j)
            state = j["state"]
            entry = dict(
                title=MODE.get(state, state) + " · " + self.label(j),
                job=j,
                back="任务",
                body="\n".join(filter(None, [stamp(j["due"]), j["model"], j["text"], j["output"]])),
            )
            if str(j.get("verify")) in ("4", "5"):
                entry["body"] = self.label(j) + "\n" + (j["output"] or "等待开始")
            if str(j.get("verify")) == "2":
                entry["body"] = self.label(j) + "\n" + (j["output"] or "等待开始")
            if str(j.get("verify")) == "3":
                from agents import job_summary

                entry["body"] = job_summary(j)
            if j["kind"] == "file":
                import json

                data = json.loads(j["text"])
                verb = {"create": "新建", "append": "追加", "rename": "重命名", "archive": "归档"}[
                    data["op"]
                ]
                entry["body"] = (
                    verb + "  " + data["name"] + "\n" + data.get("text", data.get("to", ""))
                )
            elif int(j.get("period") or 0):
                entry["body"] = "每 " + j["period"] + " 秒重复\n" + entry["body"]
            if self.page == "首页":
                entry["back"] = "首页"
            if state == "review":
                label = (
                    "打开 " + self.apps.get(j["text"], "?")
                    if j["kind"] == "app"
                    else "确认执行" + (" · 消耗积分" if j["model"] else "")
                )
                if str(j.get("verify")) == "2":
                    from extensions import parse_job

                    spec, question = parse_job(j["text"])
                    n = len(spec["roles"]) + 3 if spec["roles"] else 1
                    entry["body"] = (
                        f"预计 {n} 次 MAP 调用 · "
                        + spec["name"]
                        + "\n"
                        + question
                        + "\n"
                        + spec["instruction"]
                    )
                    label = "确认团队任务 · 消耗积分"
                entry.update(button=label, action=("approve", j))
            if state in ("queued", "running", "pc_wait", "paused"):
                entry.update(button="取消任务", action=("cancel", j["id"]))
                if state in ("queued", "paused"):
                    entry.update(
                        alt="暂停" if state == "queued" else "恢复",
                        alt_action=("pause" if state == "queued" else "resume", j["id"]),
                    )
                if (
                    state == "paused"
                    and str(j.get("verify")) in ("4", "5")
                    and "继续任务 " in j.get("output", "")
                ):
                    entry.update(alt="回答", alt_action=("guide", "继续任务 " + str(j["id"]) + " "))
            if state == "done" and j["model"] == "VoxCPM2":
                entry.update(button="播放语音", action=("play", j["id"]))
            self.goto("详情", entry)
        if op == "cancel":
            self.call("tasks", op="cancel", id=a)
            self.goto(self.item["back"])
        if op in ("pause", "resume"):
            self.call("tasks", op=op, id=a)
            self.goto("后台中心")
        if op == "approve":
            res = self.call(
                "tasks", op="approve", id=a["id"], app=a["text"] if a["kind"] == "app" else ""
            )
            self.goto(self.item["back"])
            if res.get("launch") in self.apps:
                return res["launch"]
