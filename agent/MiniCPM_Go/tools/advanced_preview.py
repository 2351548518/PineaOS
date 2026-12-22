"""Render actual Panel screens from synthetic local data. No board APIs or network."""

from contextlib import ExitStack
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
sys.path.insert(0, str(ROOT / "app"))
import agents
import background
import community_ui
import extensions
from panel import Panel
import plugins


class Fixtures:
    def __init__(self):
        self.jobs = {}
        self.plugin = (ROOT / "examples" / "format.plugin.json").read_text("utf8")
        self.source = "format.plugin.json"

    def __call__(self, route, **req):
        if route == "home":
            return {"session": {"id": "1", "name": "松果实验室"}}
        if route == "files":
            if req["op"] == "list":
                return {"files": [{"name": self.source}]}
            if req["op"] == "read" and req["name"] == self.source:
                return {"text": self.plugin, "size": str(len(self.plugin.encode()))}
        if route == "tasks":
            if req["op"] == "list":
                return {"jobs": list(self.jobs.values())}
            if req["op"] == "get":
                return self.jobs[str(req["id"])]
            if req["op"] == "add" and req.get("agent") == "yes":
                jid = str(len(self.jobs) + 1)
                replies = [
                    "保留测点编号、采集时间和温度。",
                    "用同一支参考温度计做对照。",
                    "表格中补充偏差和备注栏。",
                ]
                count = len(agents.unpack(req["text"])["chain"])
                self.jobs[jid] = dict(
                    id=jid,
                    sid="1",
                    verify="3",
                    text=req["text"],
                    state="done",
                    output=agents.dump(dict(reports=replies[:count], error="")),
                )
                return {"id": jid}
        raise AssertionError("unexpected offline request: " + route)


def cards():
    examples = [
        (
            "硬件实验记录",
            "松果实验室",
            "按变量、步骤与结果整理实验",
            "根据我提供的记录整理实验目的、控制变量、操作步骤和观察结果。缺少的数据标为待补测。",
        ),
        (
            "日志时间线",
            "维护组",
            "按先后顺序提取异常和恢复动作",
            "从日志中提取关键事件，按时间排序。",
        ),
        (
            "项目交接单",
            "开发小组",
            "列出进度、阻塞和待办事项",
            "整理已完成事项、待处理问题和下一步。",
        ),
        (
            "传感器选型",
            "传感器小组",
            "对比精度、功耗与接口",
            "按我给出的指标比较传感器，保留单位。",
        ),
        ("展台讲解稿", "演示组", "准备一分钟的产品演示", "从介绍里提取一分钟的口头讲解稿。"),
    ]
    return [
        extensions._card(extensions.descriptor(title, prompt, description=summary), source=author)
        for title, author, summary, prompt in examples
    ]


def render():
    out = ROOT / "build"
    out.mkdir(exist_ok=True)
    if out.is_symlink():
        raise ValueError("preview output must be a real directory")
    with ExitStack() as ctx:
        tmp = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        tmp.chmod(0o700)
        for module, key, item in (
            (agents, "STATE", tmp),
            (extensions, "STATE", tmp),
            (background, "UI", tmp),
            (background, "TALK", tmp / "talk.json"),
        ):
            ctx.enter_context(patch.object(module, key, item))
        # Freeze local wall time only in the agent fixture, never globally.
        start = int(datetime(2026, 6, 18, 10, 15).timestamp())
        ticks = iter(range(start, start + 3600, 60))
        ctx.enter_context(patch.object(agents, "time", SimpleNamespace(time=lambda: next(ticks))))
        ctx.enter_context(
            patch("socket.socket.connect", side_effect=AssertionError("no connections in preview"))
        )
        ctx.enter_context(
            patch("socket.getaddrinfo", side_effect=AssertionError("no DNS in preview"))
        )
        ctx.enter_context(
            patch("subprocess.Popen", side_effect=AssertionError("no subprocess in preview"))
        )
        ctx.enter_context(patch.object(community_ui, "fetch", return_value=(cards(), 0)))
        service = Fixtures()
        p = Panel(service)
        p.sid = "1"
        pages = []

        def save(name, page):
            frame = p.render()
            if (
                p.page != page
                or frame.size != (640, 480)
                or p.banner
                or any(box == (20, 250, 310, 332) for box, _ in p.actions)
            ):
                raise AssertionError((name, p.page, page, p.banner))
            for (l, t, r, b), key in p.actions:
                if not 0 <= l < r <= 640 or not 0 <= t < b <= 480:
                    raise AssertionError((page, key))
            target = out / ("v06-" + name + ".png")
            if target.is_symlink():
                raise ValueError("invalid preview path")
            frame.save(target)
            pages.append(target.name)

        board = agents.Board(service, p.sid)
        lead, tech, review, editor = [board.create(*pair) for pair in agents.PRESETS]
        for aid in (lead, tech, review):
            board.edit(aid, enabled=True)
        board.edit(lead, memory="实验记录使用摄氏度，每组保留原始数据。")
        board.edit(tech, model="MiniCPM5-1B")
        done = board.plan(lead, "为温度校准实验设计记录表")
        board.submit(board.preview(done, [lead, tech, review]))
        board.sync()
        board.mail(tech, lead, "三个测点的采样间隔都设为 5 秒。")
        board.mail(review, lead, "对照组也需要记录室温。")
        board.mail(editor, lead, "看板说明控制在 80 字以内。")
        board.plan(tech, "检查采样间隔和单位")
        board.plan(review, "核对表格中的异常值")
        work = board.plan(lead, "设计一份温度传感器的校准方案")
        p.handle("lab:more")
        save("more", "进阶工具")
        p.handle("agents:home")
        save("agents", "长期智能体")
        p.handle(("agents:role", lead))
        save("role", "角色主页")
        p.handle("agents:edit")
        save("memory", "身份与记忆")
        p.handle("back")
        p.handle("agents:inbox")
        save("inbox", "角色信箱")
        p.handle(("agents:board", None))
        save("board", "协作任务板")
        p.handle(("agents:card", done))
        save("result", "执行记录")
        p.handle(("agents:card", work))
        p.handle("agents:route")
        for aid in (tech, review):
            p.handle("agents:append")
            p.handle(("agents:picked", aid))
        save("relay", "接力顺序")
        p.handle(("agents:review", 300))
        save("approval", "详情")

        p.handle("plugin:home")
        p.handle("plugin:files")
        p.handle(("plugin", "preview", service.source))
        save("source", "详情")
        p.handle("plugin:add")
        save("plugin", "插件管理")
        p.handle("plugin:toggle")
        p.handle("plugin:ask")
        p.input_text = "参考温度计#万用表#数据线"
        p.handle("send")
        save("run", "详情")
        p.handle("plugin:home")
        save("plugins", "代码插件")

        p.handle("community:home")
        save("connect", "自托管社区")
        with patch.object(p, "run_async", side_effect=lambda f: f()):
            p.handle("community:refresh")
        save("community", "自托管社区")
        p.handle("community:read-0")
        save("template", "详情")
        p.handle("lab:exclusive")
        save("exclusive", "详情")
        p.handle("lab:devices")
        save("devices", "设备检测")
        p.lab_action("connect", "demo@lab.example:22")
        save("host", "终端启动")
        print("Rendered", len(pages), "offline previews:", ", ".join(pages))
        return pages


if __name__ == "__main__":
    render()
