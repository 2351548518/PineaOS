"""Small-screen planner, schedules, reusable prompts and local conversation search."""

from contextlib import contextmanager, closing
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import sqlite3
import time
import unicodedata

from chat_ui import BG, CARD, MINT, GOLD, TINT, TEAL, TEXT, MUTE, LINE

STATE = Path("/var/lib/minicpm-go-ui")
HUB, PLAN, AUTO, SKILLS, SEARCH = "效率中心", "目标与计划", "自动化", "技能库", "全局搜索"
TASKS = {
    "reminder": "文字提醒",
    "status": "系统检查",
    "inventory": "盘点文件",
    "export": "导出记录",
    "chat": "定时问答",
}
STATUS = {
    "queued": "待执行",
    "review": "待确认",
    "running": "运行中",
    "cancelled": "已取消",
    "paused": "已暂停",
    "failed": "失败",
    "done": "完成",
}
ROLES = {
    "note": "笔记",
    "tool": "工具",
    "user": "提问",
    "assistant": "回答",
    "plan": "计划",
    "result": "结果",
}
BUILTIN = [
    (
        "拆解目标",
        "请把下面的目标拆解为可以逐项验收的操作步骤，每行一项，以「- 」开头。只规划，不执行。\n",
    ),
    ("复盘会话", "总结当前会话中已确认的事实、决定、阻碍和下一步。缺乏依据的内容标明待确认。"),
    (
        "排查故障",
        "根据下面的现象，列出最可能的三个原因。按照从低风险到高风险的顺序给出排查步骤。\n",
    ),
    ("审阅代码", "检查以下代码的边界条件、资源占用和潜在错误，并提出尽量少的修改。\n"),
    ("核对板况", "请查询本机系统状态。列出可用内存、剩余存储和开机时长，说明你实际观察到了什么。"),
    ("翻译", "翻译下面的内容，中文译为英文，英文译为中文。保留代码、文件名和数值。\n"),
    ("摘要", "摘要以下内容。先写一句结论，再用三条要点列出证据。\n"),
    ("整理笔记", "请根据本会话最近的笔记，整理一个 Markdown 格式的待办清单。仅输出清单。"),
]


@contextmanager
def database():
    # The foreground owns this private directory. Never open the service's database as root.
    path = STATE / "productivity.sqlite3"
    if STATE.is_symlink() or path.is_symlink():
        raise ValueError("效率中心数据路径异常")
    if os.name == "posix":
        st = STATE.stat()
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise ValueError("请检查效率中心目录权限")
    try:
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA cache_size=-128")
            if not db.execute("PRAGMA user_version").fetchone()[0]:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS goals(sid TEXT PRIMARY KEY, title TEXT, paused INT);
                    CREATE TABLE IF NOT EXISTS steps(id INTEGER PRIMARY KEY AUTOINCREMENT,
                        sid TEXT, text TEXT, done INT DEFAULT 0, UNIQUE(sid,text));
                    CREATE TABLE IF NOT EXISTS prompts(id INTEGER PRIMARY KEY AUTOINCREMENT,
                        sid TEXT, title TEXT, text TEXT);
                    PRAGMA user_version=1;
                """)
                path.chmod(0o600)
            yield db
    except sqlite3.Error as exc:
        raise ValueError("本地计划库不可用，请检查存储") from exc


def clean(text, limit):
    if not isinstance(text, str) or not text.strip() or "\0" in text or len(text.strip()) > limit:
        raise ValueError(f"请输入 1 至 {limit} 个字符")
    return text.strip()


def snapshot(db, sid):
    goal = db.execute("SELECT * FROM goals WHERE sid=?", (sid,)).fetchone()
    steps = [
        dict(r)
        for r in db.execute("SELECT id,text,done FROM steps WHERE sid=? ORDER BY id", (sid,))
    ]
    return dict(
        goal=goal["title"] if goal else "",
        paused=bool(goal and goal["paused"]),
        steps=steps,
        total=len(steps),
        completed=sum(t["done"] for t in steps),
    )


def plan_action(sid, op="list", text="", id=0, **_):
    """Voice and panel share the same per-session checklist, with no implicit execution."""
    sid = str(sid)
    if not sid.isdecimal():
        raise ValueError("请先选择会话")
    with database() as db:
        if op == "goal":
            db.execute(
                "INSERT INTO goals VALUES(?,?,0) ON CONFLICT(sid) DO UPDATE SET title=excluded.title",
                (sid, clean(text, 240)),
            )
        elif op == "add":
            db.execute("INSERT OR IGNORE INTO steps(sid,text) VALUES(?,?)", (sid, clean(text, 360)))
        elif op in ("pause", "resume"):
            if not db.execute(
                "UPDATE goals SET paused=? WHERE sid=?", (int(op == "pause"), sid)
            ).rowcount:
                raise ValueError("请先设定目标")
        elif op in ("done", "reopen"):
            if not isinstance(id, int) or not 0 < id <= 2**63 - 1:
                raise ValueError("请提供步骤编号")
            if not db.execute(
                "UPDATE steps SET done=? WHERE sid=? AND id=?", (int(op == "done"), sid, id)
            ).rowcount:
                raise ValueError("当前会话中没有此步骤")
        elif op != "list":
            raise ValueError("未知计划操作")
        data = snapshot(db, sid)
    # Keep completed steps accessible without drowning pending work in the voice reply.
    data["steps"] = sorted(data["steps"], key=lambda s: s["done"])[:10]
    for item in data["steps"]:
        item["text"] = item["text"][:120]
    data["message"] = f'已完成 {data["completed"]}/{data["total"]} 项'
    if data["total"] > len(data["steps"]):
        data["message"] += "，完整清单在目标与计划中"
    return data


def parse_steps(answer):
    pattern = r"^\s*(?:[-*•+]|\d+[.、)）])\s*(?:\[[ xX]\]\s*)?(.+?)\s*$"
    lines = (m.group(1) for line in answer.splitlines() if (m := re.match(pattern, line)))
    return list(dict.fromkeys(t for t in lines if len(t) <= 360))


def fold(value):
    return unicodedata.normalize("NFKC", value).casefold()


def excerpt(value, terms):
    """Require every term, independent of order, and center the excerpt on the first hit."""
    text = " ".join(value.split())
    flat = fold(text)
    positions = [flat.find(t) for t in terms]
    if -1 in positions:
        return None
    start = max(0, min(positions, default=0) - 7)
    return ("…" if start else "") + text[start : start + 70]


def interval(sec):
    if not sec:
        return "仅一次"
    for unit, name in ((86400, "天"), (3600, "小时"), (60, "分钟"), (1, "秒")):
        if sec % unit == 0:
            return f"每 {sec // unit} {name}"


def parse_time(value, now):
    """Accept a relative number of minutes or the next occurrence of a local HH:MM."""
    value = fold(value).strip()
    if value.isdecimal():
        if len(value) > 6 or int(value) > 525600:
            raise ValueError("最多延迟 365 天")
        return now + int(value) * 60
    if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", value):
        raise ValueError("请输入分钟数或时间，如 14:30")
    h, m = map(int, value.split(":"))
    target = datetime.fromtimestamp(now).replace(hour=h, minute=m, second=0, microsecond=0)
    if target.timestamp() <= now:
        target += timedelta(days=1)
    return int(target.timestamp())


def action(name, *args):
    return ("productivity", name, *args)


class Productivity:
    def _work_call(self, route, **args):
        return self.call(route, _sid=self.sid, **args)

    def _work_back(self, page=None):
        return (page or self.page, self.item, self.pos)

    def _work_return(self, source):
        page, item, pos = source
        self.goto(page, item)
        self.pos = pos

    def _work_ask(self, label, cmd, initial="", numeric=False):
        if self.live and self.live.active:
            raise ValueError("请先结束通话再输入")
        draft = (self.input_text, self.pinyin, self.candidate, self.language, self.upper)
        self.goto(
            label,
            dict(
                work_edit=cmd,
                _work_source=self._work_back(),
                draft=draft,
                label=label,
                numeric=numeric,
            ),
        )
        self.input_text, self.pinyin, self.candidate = initial, "", 0
        self.language, self.upper = ("123" if numeric else "中"), False

    def _work_keyboard(self):
        self.input_page()
        # Reuse the normal keyboard but replace chat-only actions and always submit locally.
        if not self.pinyin:
            self.actions = [a for a in self.actions if a[1] not in ("compose", "compose_note")]
            self.box((0, 113, 639, 171), None, BG, 0)
            self.text(20, 140, "输入内容后点「完成」", 17, MUTE)
            self.button((468, 116, 628, 166), "清空", action("clear"), CARD, 18)
        self.button((415, 391, 631, 467), "完成", "send", MINT, 22)

    def _work_edit_key(self, key):
        if key == action("clear"):
            self.input_text = self.pinyin = ""
            return
        if key not in ("首页", "back", "send"):
            self.edit(key)
            return
        if key == "send" and self.pinyin:
            raise ValueError("请先选字或按空格保留拼音")
        form = self.item
        value = self.input_text.strip()
        if key == "send" and not value:
            raise ValueError("请先输入内容")
        self.input_text, self.pinyin, self.candidate, self.language, self.upper = form["draft"]
        if key == "首页":
            self.goto("首页")
            return
        self._work_return(form["_work_source"])
        if key == "send":
            try:
                self._work_run(form["work_edit"], value)
            except (ValueError, OSError):
                self._work_ask(form["label"], form["work_edit"], value, form["numeric"])
                raise

    def _work_rows(self, rows, start=135, count=4, stride=63):
        pages = max(1, (len(rows) + count - 1) // count)
        self.pos = max(0, min(self.pos, pages - 1))
        for i, (title, sub, key) in enumerate(rows[self.pos * count : (self.pos + 1) * count]):
            top = start + i * stride
            self.box((18, top, 622, top + stride - 6), key, CARD, 13)
            self.text(35, top + 18, title, 20, TEXT, 522)
            self.text(35, top + stride - 21, sub, 16, MUTE, 536)
            self.glyph("arrow", 593, top + stride // 2, MUTE, 20)
        self.pager(pages)

    def _work_detail(self, title, body, label=None, cmd=None):
        obj = dict(title=title, body=body, _work_source=self._work_back())
        if label:
            obj.update(button=label, action=cmd)
        self.goto("详情", obj)

    def _work_prefill(self, text, fresh=False):
        if self.live and self.live.active:
            raise ValueError("请先结束通话")
        if len((text + "\n" + self.input_text).encode()) > 12000:
            raise ValueError("草稿过长，请先精简")
        if fresh:
            if self.input_text or self.pinyin:
                raise ValueError("请先处理当前输入草稿")
            sessions = self._work_call(
                "sessions", op="new", name="技能 " + datetime.now().strftime("%m%d-%H%M%S")
            )["sessions"]
            self.sid = next(s["id"] for s in sessions if s["active"] == "1")
        else:
            self._work_call("info")
        self.input_text = text + ("\n" + self.input_text if self.input_text else "")
        self.note_mode = False
        self.goto("输入")

    def _work_hub(self):
        options = [
            (PLAN, "拆解、核对与导出", "tasks", MINT, TINT),
            (AUTO, "定时、周期与执行历史", "stats", "#3A64C8", "#E5ECFE"),
            (SKILLS, "提示词与自定义模板", "tools", "#7759BC", "#F1EBFF"),
            (SEARCH, "跨会话查找原文", "chat", "#A55616", "#FFF0DD"),
        ]
        for i, (title, sub, icon, fg, bg) in enumerate(options):
            x, y = 18 + i % 2 * 307, 81 + i // 2 * 146
            self.box((x, y, x + 296, y + 134), title, CARD)
            self.target(x + 42, y + 46, icon, title, 50, bg, fg, 28)
            self.text(x + 82, y + 46, title, 24)
            self.text(x + 23, y + 99, sub, 18, MUTE, 260)
        self.button((18, 385, 311, 464), "任务中心", "任务", CARD, 21)
        self.button((321, 385, 622, 464), "本会话用量", action("usage"), CARD, 21)

    def _work_plan(self):
        with database() as db:
            data = snapshot(db, self.sid)
        self.box((18, 71, 622, 166), action("goal"), TINT)
        self.text(35, 97, data["goal"] or "点这里设定目标", 22, TEAL, 442)
        self.text(35, 138, f'进度  {data["completed"]} / {data["total"]}', 18, TEAL)
        self.box((199, 135, 452, 143), None, "#C1DED8", 4)
        if data["completed"]:
            self.box((199, 135, 199 + 253 * data["completed"] // data["total"], 143), None, MINT, 4)
        if data["goal"]:
            self.button(
                (488, 88, 607, 149),
                "继续" if data["paused"] else "暂停",
                action("resume" if data["paused"] else "pause"),
                CARD,
                20,
            )
        for i, (label, cmd) in enumerate(
            [("加步骤", "step"), ("帮我拆解", "breakdown"), ("导入", "import"), ("导出", "export")]
        ):
            x = 18 + i * 153
            self.button((x, 177, x + 145, 230), label, action(cmd), MINT if not i else CARD, 19)
        pages = max(1, (data["total"] + 2) // 3)
        self.pos = max(0, min(self.pos, pages - 1))
        if not data["steps"]:
            self.text(32, 286, "可以手动加步骤，也可以请模型拆解目标。", 20, MUTE)
            self.text(32, 331, "模型回复后，点「导入」预览清单。", 19, MUTE)
        for i, row in enumerate(data["steps"][self.pos * 3 : self.pos * 3 + 3]):
            top = 238 + i * 54
            self.box((18, top, 622, top + 49), action("view_step", row), CARD, 12)
            self.text(84, top + 24, row["text"], 19, MUTE if row["done"] else TEXT, 475)
            self.glyph("arrow", 591, top + 24, MUTE, 19)
            self.box(
                (18, top, 76, top + 49),
                action("reopen" if row["done"] else "done", row["id"]),
                TINT,
                12,
            )
            if row["done"]:
                self.glyph("check", 47, top + 24, MINT, 24)
            else:
                self.d.ellipse((37, top + 15, 56, top + 34), outline=MINT, width=2)
        self.pager(pages)

    def _work_skills(self):
        self.button((18, 73, 310, 125), "＋ 自定义", action("new_prompt"), MINT, 20)
        self.button((321, 73, 622, 125), "收藏上次提问", action("save_last"), CARD, 20)
        with database() as db:
            own = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM prompts WHERE sid=? ORDER BY id DESC", (self.sid,)
                )
            ]
        items = own + [dict(title=k, text=v) for k, v in BUILTIN]
        self._work_rows(
            [
                (
                    s["title"],
                    ("自定义" if "id" in s else "内置") + " · " + s["text"],
                    action("skill", s),
                )
                for s in items
            ]
        )

    def _work_step(self):
        s = self.item["step"]
        self.text(23, 96, f'第 {s["id"]} 项 · ' + ("已完成" if s["done"] else "待办"), 20, TEAL)
        self.box((18, 126, 622, 306), action("read_step"), CARD)
        for i, line in enumerate(re.findall(r".{1,26}", " ".join(s["text"].split()))[:4]):
            self.text(36, 152 + 31 * i, line, 20, TEXT, 562)
        self.text(36, 280, "点开查看全文", 16, MUTE)
        self.button((18, 318, 310, 380), "编辑", action("edit_step"), CARD, 20)
        self.button((321, 318, 622, 380), "移除", action("remove_step"), CARD, 20)
        self.button(
            (18, 394, 310, 466),
            "重新打开" if s["done"] else "标记完成",
            action("toggle_step"),
            CARD,
            20,
        )
        self.button((321, 394, 622, 466), "带入对话", action("advance", s), MINT, 20)

    def _work_skill(self):
        prompt = self.item["prompt"]
        self.text(22, 96, prompt["title"], 24, TEAL, 592)
        self.box((18, 131, 622, 308), action("full"), CARD)
        for i, line in enumerate(re.findall(r".{1,26}", " ".join(prompt["text"].split()))[:4]):
            self.text(36, 157 + 31 * i, line, 20, TEXT, 567)
        self.text(36, 286, "点开查看全文。使用时会先填入输入框。", 16, MUTE)
        if "id" in prompt:
            self.button((18, 320, 310, 382), "编辑内容", action("edit_prompt"), CARD, 19)
            self.button((322, 320, 622, 382), "移除模板", action("remove_prompt"), CARD, 19)
        self.button((18, 394, 310, 467), "新会话中用", action("use", True), CARD, 21)
        self.button((322, 394, 622, 467), "在当前会话用", action("use", False), MINT, 21)

    def _work_auto(self):
        mode = self.item.get("mode", "active")
        for i, (text, key) in enumerate(
            [("待执行", "active"), ("已结束", "past"), ("新建自动化", "create_task")]
        ):
            x = 18 + 204 * i
            self.button((x, 73, x + 196, 125), text, action(key), MINT if mode == key else CARD, 19)
        rows = []
        for j in self._work_call("tasks")["jobs"]:
            if j["kind"] not in TASKS:
                continue
            if j["kind"] == "chat" and j["model"] not in ("MiniCPM5-1B", "MiniCPM5-2B"):
                continue
            active = j["state"] in ("queued", "running", "review", "paused")
            if active != (mode == "active"):
                continue
            due = datetime.fromtimestamp(int(j["due"])).strftime("%m/%d %H:%M")
            rule = interval(int(j["period"]))
            rows.append(
                (
                    j["text"] or TASKS[j["kind"]],
                    f'#{j["id"]} · {STATUS[j["state"]]} · {due} · {rule}',
                    action("show_job", j),
                )
            )
        if not rows:
            self.text(29, 210, "没有匹配的任务，点右上角新建。", 21, MUTE)
        self._work_rows(rows)

    def _work_schedule(self):
        draft = self.item["draft"]
        kind = draft["kind"]
        self.text(22, 95, "任务", 18, MUTE)
        self.button((125, 72, 622, 124), TASKS[kind] + "   ›", action("pick_type"), CARD, 20)
        if kind in ("reminder", "chat"):
            self.box((18, 135, 622, 195), action("edit_task"), CARD)
            self.text(35, 164, draft["text"] or "点这里填写内容", 20, TEXT, 555)
        else:
            self.text(22, 164, "本机执行，不调用模型", 19, TEAL)
        self.text(22, 235, "首次", 18, MUTE)
        first = draft["first"]
        label = first if ":" in first else f"{first} 分钟后" if first != "0" else "立即"
        self.button((125, 207, 339, 264), label + "   ›", action("first"), CARD, 20)
        self.button(
            (351, 207, 622, 264), interval(draft["period"]) + "   ›", action("repeat"), CARD, 20
        )
        self.text(22, 302, "间隔", 18, MUTE)
        for i, (t, p) in enumerate(
            [("一次", 0), ("每小时", 3600), ("每天", 86400), ("每周", 604800)]
        ):
            x = 125 + i * 126
            self.button(
                (x, 275, x + 119, 331),
                t,
                action("every", p),
                TINT if p == draft["period"] else CARD,
                18,
            )
        self.text(
            22,
            361,
            "问答按个人额度计费，定时问答使用 MiniCPM5-1B"
            if kind == "chat"
            else "可用分钟数或 24 小时时间，间隔从上次完成时计算。",
            17,
            GOLD if kind == "chat" else MUTE,
        )
        self.button((18, 396, 310, 466), "只运行一次", action("review", True), CARD, 20)
        self.button((322, 396, 622, 466), "核对安排", action("review", False), MINT, 21)

    def _work_review(self, now_only):
        draft = self.item["draft"]
        kind = draft["kind"]
        body = (
            clean(draft["text"], 240 if kind == "reminder" else 3000)
            if kind in ("chat", "reminder")
            else ""
        )
        now = int(time.time())
        first = "0" if now_only else draft["first"]
        due = parse_time(first, now)
        period = 0 if now_only else draft["period"]
        when = datetime.fromtimestamp(due).astimezone().strftime("%m/%d %H:%M:%S %Z")
        rule = ("立即" if due == now else when) + " · " + interval(period)
        if kind == "chat":
            rule += "\nMiniCPM5-1B · 每次执行均计费"
        payload = dict(kind=kind, text=body, model="MiniCPM5-1B", period=period)
        self._work_detail(
            TASKS[kind], rule + "\n" + body, "确认执行", action("authorize", payload, due, now)
        )

    def _work_search(self):
        q = self.item.get("query", "")
        self.box((18, 73, 477, 126), action("query"), CARD, 14)
        self.text(33, 98, q or "搜索标题与消息，空格分词", 19, TEXT if q else MUTE, 415)
        self.button(
            (487, 73, 622, 126),
            "查更早" if self.item.get("before") else "重查",
            action("more"),
            CARD,
            18,
        )
        rows = self.item.get("hits", [])
        if not rows and q:
            self.text(26, 184, "这批记录没有匹配项", 20, MUTE)
        if not q:
            self.text(26, 171, "最近的会话", 19, MUTE)
            for i, s in enumerate(self._work_call("sessions")["sessions"][:4]):
                top = 202 + i * 64
                self.box((18, top, 622, top + 57), action("jump", s["id"]), CARD)
                self.text(34, top + 28, s["name"], 20, TEXT, 535)
                self.glyph("arrow", 591, top + 28, MUTE, 19)
            return
        self._work_rows(rows)

    def _work_find(self, q, before=None):
        terms = fold(q).split()
        hits = []
        if before is None:
            for s in self._work_call("sessions")["sessions"]:
                if excerpt(s["name"], terms) is not None:
                    hits.append((s["name"], "会话标题 · 点按进入", action("jump", s["id"])))
        # Bound each interaction to keep the display responsive on long histories.
        for _ in range(4):
            rows = self._work_call("search", before=before or 999999999)["matches"]
            for row in rows:
                snippet = excerpt(row["text"], terms)
                if snippet is not None:
                    date = datetime.fromtimestamp(int(row["ts"])).strftime("%m/%d %H:%M")
                    subtitle = f'{ROLES.get(row["kind"], "记录")} · {date} · {row["name"]}'
                    hits.append(
                        (snippet, subtitle, action("match", row["name"], row["text"], row["sid"]))
                    )
            before = rows[-1]["id"] if len(rows) == 64 else None
            if not before or hits:
                break
        self.goto(SEARCH, dict(query=q, before=before, hits=hits, back=HUB))

    def productivity_content(self):
        if self.item is None and self.page in (PLAN, AUTO, SKILLS, SEARCH):
            self.item = dict(back=HUB)
        item = self.item if isinstance(self.item, dict) else {}
        if item.get("work_edit"):
            self._work_keyboard()
        elif self.page == HUB:
            self._work_hub()
        elif self.page == PLAN:
            self._work_plan()
        elif self.page == SKILLS:
            self._work_skills()
        elif self.page == SEARCH:
            self._work_search()
        elif self.page == AUTO:
            self._work_auto()
        elif self.page == "查看自动化":
            job = self.item["job"]
            self.text(21, 100, TASKS[job["kind"]] + ' #' + job["id"], 23, TEAL)
            when = datetime.fromtimestamp(int(job["due"])).strftime("%m/%d %H:%M")
            self.text(
                21,
                143,
                f'{STATUS[job["state"]]} · {when} · {interval(int(job["period"]))}',
                19,
                MUTE,
            )
            self.box((18, 178, 622, 359), action("inspect_job", job), CARD)
            self.text(39, 211, job["text"] or TASKS[job["kind"]], 21, TEXT, 560)
            self.text(39, 258, job["output"] or "暂无结果", 18, MUTE, 560)
            self.text(39, 314, "点开可查看完整内容和任务操作", 18, MINT)
            self.button((18, 387, 212, 464), "查看详情", action("inspect_job", job), CARD, 21)
            if job["state"] in ("queued", "paused"):
                self.button(
                    (222, 387, 417, 464),
                    "暂停" if job["state"] == "queued" else "恢复",
                    action("hold", job),
                    CARD,
                    21,
                )
            self.button((427, 387, 622, 464), "复制安排", action("copy_task", job), MINT, 21)
        elif self.page == "模板详情":
            self._work_skill()
        elif self.page == "计划步骤":
            self._work_step()
        elif self.page == "自动化设置":
            self._work_schedule()
        elif self.page == "选择任务":
            for i, (key, label) in enumerate(TASKS.items()):
                y = 76 + i * 78
                self.button((18, y, 622, y + 67), label, action("set_kind", key), CARD, 21)
        else:
            return False
        return True

    def productivity_handle(self, key):
        item = self.item if isinstance(self.item, dict) else {}
        if key in (HUB, PLAN, AUTO, SKILLS, SEARCH):
            if not self.sid:
                self.sid = self.call("home")["session"]["id"]
            self.goto(key, dict(back="功能" if key == HUB else HUB))
        elif item.get("work_edit") and key not in ("stop", "exit"):
            self._work_edit_key(key)
        elif isinstance(key, tuple) and key[0] == "productivity":
            self._work_run(*key[1:])
        elif key == "back" and item.get("_work_source"):
            self._work_return(self.item["_work_source"])
        else:
            return False
        return True

    def _work_run(self, cmd, *args):
        if cmd.startswith("file_"):
            value = args[0]
            if cmd == "file_create":
                self.goto("文件", dict(pending_name=value))
                self._work_ask("文件正文", "file_write")
                return
            if cmd == "file_write":
                self._work_call("files", op="create", name=self.item["pending_name"], text=value)
            if cmd == "file_export":
                self._work_call("files", op="create", name=value, text=self.item["body"])
            if cmd == "file_append":
                self._work_call("files", op="append", name=self.item["title"], text=value)
            if cmd == "file_rename":
                self._work_call("files", op="rename", name=self.item["title"], to=value)
            self.goto("文件")
            return
        if cmd in (
            "goal",
            "step",
            "done",
            "reopen",
            "pause",
            "resume",
            "view_step",
            "breakdown",
            "import",
            "apply_steps",
            "export",
            "advance",
            "read_step",
            "edit_step",
            "remove_step",
            "delete_step",
            "toggle_step",
        ):
            self._work_plan_action(cmd, *args)
        elif cmd in (
            "active",
            "past",
            "create_task",
            "edit_task",
            "first",
            "repeat",
            "every",
            "pick_type",
            "set_kind",
            "review",
            "authorize",
            "show_job",
            "copy_task",
            "inspect_job",
            "hold",
            "resume_job",
        ):
            self._work_timer_action(cmd, *args)
        elif cmd == "query":
            if args:
                self._work_find(args[0])
            else:
                self._work_ask("搜索关键词", "query", self.item.get("query", ""))
        elif cmd == "more":
            if self.item.get("query"):
                self._work_find(self.item["query"], self.item.get("before"))
            else:
                self._work_ask("搜索关键词", "query")
        elif cmd == "jump":
            if self.live and self.live.active:
                raise ValueError("请先结束通话")
            self._work_call("sessions", op="switch", id=args[0])
            self.goto("首页")
        elif cmd == "match":
            self._work_detail(args[0], args[1], "进入此会话", action("jump", args[2]))
        elif cmd == "usage":
            rows = self._work_call("history")["events"]
            totals = {}
            for row in rows:
                if row["kind"] == "usage" and (
                    m := re.fullmatch(r"(.+) · (\d+) tokens", row["text"])
                ):
                    totals[m[1]] = totals.get(m[1], 0) + int(m[2])
            body = "\n".join(f"{k}   {v:,}" for k, v in totals.items()) or "暂无用量回执"
            self._work_detail(
                "各模型 Token 数",
                body
                + "\n\n仅合计最近 80 条记录中的模型回执。实时语音不计入。实际扣费以 MAP 为准。",
            )
        else:
            self._work_skill_action(cmd, *args)

    def _work_plan_action(self, cmd, *args):
        self._work_call("info")
        with database() as db:
            data = snapshot(db, self.sid)
        if cmd in ("goal", "step"):
            if not args:
                self._work_ask(
                    "设置目标" if cmd == "goal" else "添加步骤",
                    cmd,
                    data["goal"] if cmd == "goal" else "",
                )
                return
            plan_action(self.sid, "goal" if cmd == "goal" else "add", args[0])
            if cmd == "step":
                self.pos = data["total"] // 3
        elif cmd == "view_step":
            self.goto("计划步骤", dict(step=args[0], _work_source=self._work_back()))
        elif cmd == "read_step":
            self._work_detail("计划步骤", self.item["step"]["text"])
        elif cmd == "edit_step":
            s = self.item["step"]
            if not args:
                return self._work_ask("编辑步骤", cmd, s["text"])
            value = clean(args[0], 360)
            with database() as db:
                if not db.execute(
                    "UPDATE OR IGNORE steps SET text=? WHERE sid=? AND id=? AND text=?",
                    (value, self.sid, s["id"], s["text"]),
                ).rowcount:
                    raise ValueError("步骤重复或已更改，请核对")
            s["text"] = value
        elif cmd == "toggle_step":
            s = self.item["step"]
            plan_action(self.sid, "reopen" if s["done"] else "done", id=s["id"])
            self._work_return(self.item["_work_source"])
        elif cmd == "remove_step":
            s = self.item["step"]
            self._work_detail("移除这一步？", s["text"], "确认移除", action("delete_step", s))
        elif cmd == "delete_step":
            s = args[0]
            with database() as db:
                if not db.execute(
                    "DELETE FROM steps WHERE sid=? AND id=? AND text=? AND done=?",
                    (self.sid, s["id"], s["text"], s["done"]),
                ).rowcount:
                    raise ValueError("步骤已更新，请返回核对")
            self.goto(PLAN, dict(back=HUB))
        elif cmd == "advance":
            if data["paused"]:
                raise ValueError("目标已暂停")
            self._work_prefill(
                f'目标为{data["goal"] or "完成清单"}。请协助当前步骤，说明完成标准。\n'
                + args[0]["text"]
            )
        elif cmd == "breakdown":
            if not data["goal"] or data["paused"]:
                raise ValueError("请先设置或恢复目标")
            self._work_prefill(BUILTIN[0][1] + data["goal"])
        elif cmd == "import":
            rows = self._work_call("history")["events"]
            steps = parse_steps(next((r["text"] for r in rows if r["kind"] == "assistant"), ""))
            if not steps:
                raise ValueError("上条回答没有编号或项目列表")
            self._work_detail(
                "导入上条回答的清单",
                "\n".join("· " + s for s in steps),
                "合并到计划",
                action("apply_steps", steps),
            )
        elif cmd == "apply_steps":
            with database() as db:
                db.executemany(
                    "INSERT OR IGNORE INTO steps(sid,text) VALUES(?,?)",
                    ((self.sid, t) for t in args[0]),
                )
            self._work_return(self.item["_work_source"])
        elif cmd == "export":
            body = "# " + (data["goal"] or "行动清单") + "\n\n"
            body += "\n".join(
                ("- [x] " if s["done"] else "- [ ] ") + s["text"] for s in data["steps"]
            )
            name = datetime.now().strftime("plan-%Y%m%d-%H%M%S.md")
            self._work_call("files", op="create", name=name, text=body)
            self._work_detail("已导出工作区文件", name)
        else:
            plan_action(self.sid, cmd, id=args[0] if args else 0)

    def _work_timer_action(self, cmd, *args):
        draft = self.item.get("draft")
        if cmd in ("active", "past"):
            self.item["mode"] = cmd
            self.pos = 0
        elif cmd == "show_job":
            job = args[0]
            self.goto("查看自动化", dict(job=job, _work_source=self._work_back()))
        elif cmd == "hold":
            job = args[0]
            if job["state"] == "paused":
                details = "到期的任务将立即排队。" + interval(int(job["period"])) + "\n"
                if job["kind"] == "chat":
                    details += "每次模型调用均计费。\n"
                self._work_detail(
                    "恢复任务 #" + job["id"],
                    details + job["text"],
                    "确认恢复",
                    action("resume_job", job["id"]),
                )
            else:
                self._work_call("tasks", op="pause", id=job["id"])
                self._work_return(self.item["_work_source"])
        elif cmd == "resume_job":
            self._work_call("tasks", op="resume", id=args[0])
            self.goto(AUTO, dict(back=HUB))
        elif cmd == "copy_task":
            job = args[0]
            first = max(0, (int(job["due"]) - int(time.time()) + 59) // 60)
            self.goto(
                "自动化设置",
                dict(
                    draft=dict(
                        kind=job["kind"],
                        first=str(first),
                        period=int(job["period"]),
                        text=job["text"],
                    ),
                    back=AUTO,
                ),
            )
        elif cmd == "inspect_job":
            self.handle(("job", args[0]))
        elif cmd == "create_task":
            self.goto(
                "自动化设置",
                dict(draft=dict(kind="reminder", first="5", period=0, text=""), back=AUTO),
            )
        elif cmd == "pick_type":
            self.goto("选择任务", dict(_work_source=self._work_back()))
        elif cmd == "set_kind":
            self._work_return(self.item["_work_source"])
            self.item["draft"]["kind"] = args[0]
        elif cmd == "edit_task":
            if args:
                draft["text"] = args[0]
            else:
                self._work_ask("填写任务内容", cmd, draft["text"])
        elif cmd == "every":
            draft["period"] = args[0]
        elif cmd == "first":
            if args:
                parse_time(args[0], int(time.time()))
                draft["first"] = fold(args[0])
            else:
                self._work_ask("分钟数或时刻", cmd, draft["first"], True)
        elif cmd == "repeat":
            if not args:
                self._work_ask("间隔分钟数", cmd, str(draft["period"] // 60), True)
            elif not args[0].isdecimal() or len(args[0]) > 6 or int(args[0]) > 525600:
                raise ValueError("请输入 0 到 525600 分钟")
            else:
                draft["period"] = int(args[0]) * 60
        elif cmd == "review":
            self._work_review(args[0])
        elif cmd == "authorize":
            payload, due, created = args
            now = int(time.time())
            if now - created > 120 or due != created and due < now:
                raise ValueError("确认已超时，请返回重新核对")
            self._work_call("tasks", op="add", delay=max(0, due - now), **payload)
            self.goto("任务")

    def _work_skill_action(self, cmd, *args):
        if cmd == "skill":
            self.goto("模板详情", dict(_work_source=self._work_back(), prompt=args[0]))
        elif cmd == "full":
            p = self.item["prompt"]
            self._work_detail(p["title"], p["text"])
        elif cmd == "new_prompt":
            if not args:
                self._work_ask("模板名称", cmd)
            else:
                self.item["title"] = clean(args[0], 36)
                self._work_ask("填写指令", "create_prompt")
        elif cmd in ("save_last", "create_prompt"):
            self._work_call("info")
            if cmd == "save_last":
                rows = self._work_call("history")["events"]
                text = next((r["text"] for r in rows if r["kind"] == "user"), None)
                if not text:
                    raise ValueError("没有最近的提问")
                label = text[:24]
            else:
                label, text = self.item["title"], args[0]
            with database() as db:
                db.execute(
                    "INSERT INTO prompts(sid,title,text) VALUES(?,?,?)",
                    (self.sid, label, clean(text, 3000)),
                )
            self.pos = 0
        elif cmd == "edit_prompt":
            p = self.item["prompt"]
            if not args:
                self._work_ask("编辑模板", cmd, p["text"])
            else:
                self._work_call("info")
                text = clean(args[0], 3000)
                with database() as db:
                    db.execute(
                        "UPDATE prompts SET text=? WHERE sid=? AND id=?", (text, self.sid, p["id"])
                    )
                p["text"] = text
        elif cmd == "remove_prompt":
            p = self.item["prompt"]
            self._work_detail(
                "移除这个自定义模板？", p["title"], "确认移除", action("drop", p["id"])
            )
        elif cmd == "drop":
            self._work_call("info")
            with database() as db:
                db.execute("DELETE FROM prompts WHERE sid=? AND id=?", (self.sid, args[0]))
            self.goto(SKILLS, dict(back=HUB))
        elif cmd == "use":
            self._work_prefill(self.item["prompt"]["text"], args[0])
