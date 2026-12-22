"""Private per-session plans and prompts. Reuse the v53 on-disk schema for migration."""

from contextlib import contextmanager, closing
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import sqlite3
import unicodedata

STATE = Path("/var/lib/minicpm-go-ui")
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
    """Voice and workspace share the same per-session checklist, with no implicit execution."""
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
