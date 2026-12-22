"""Render the actual board UI without microphone, camera, or network."""

import os, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if sys.platform == "win32":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
sys.path.insert(0, str(root / "app"))
from panel import Panel, icon


def startup():
    """Build a content-free loading frame, decoded by Maix before the UI imports."""
    from PIL import Image, ImageDraw
    from panel import font
    from chat_ui import BG, TEXT, MUTE, MINT

    frame = Image.new("RGB", (640, 480), BG)
    d = ImageDraw.Draw(frame)
    mark = icon(108)
    frame.paste(mark, (266, 121), mark)
    d.text((320, 268), "MiniCPM Go", anchor="mm", font=font(32), fill=TEXT, stroke_width=1)
    d.text((320, 315), "正在打开工作区", anchor="mm", font=font(19), fill=MUTE)
    for x, c in zip((300, 320, 340), ("#A0DAD1", "#56B6A7", MINT)):
        d.ellipse((x - 4, 365, x + 4, 373), fill=c)
    return frame


events = []
jobs = []


def demo(name, **kwargs):
    return {
        "timeline": {
            "session": {"name": "日常", "id": "1"},
            "events": events,
            "jobs": jobs,
            "key": "yes",
        },
        "background": {"jobs": jobs, "recent": [], "memory_kb": "5112"},
        "sessions": {
            "sessions": [
                {"name": "日常", "id": "1", "active": "1"},
                {"name": "传感器选型", "id": "2", "active": "0"},
            ]
        },
        "tasks": {
            "jobs": [
                {
                    "kind": k,
                    "state": s,
                    "id": str(4 - i),
                    "text": t,
                    "due": "1797599400",
                    "model": "MiniCPM5-1B" if k == "chat" else "",
                    "period": "3600" if k == "status" else "0",
                    "sid": "1",
                    "output": "",
                }
                for i, (k, s, t) in enumerate(
                    [
                        ("app", "review", "camera"),
                        ("chat", "running", "给我整理今天的开发计划"),
                        ("status", "queued", ""),
                        ("export", "done", ""),
                    ]
                )
            ]
        },
        "files": {"files": []},
    }[name]


if __name__ == "__main__":
    output = root / "build"
    output.mkdir(exist_ok=True)
    if "--keep-icon" not in sys.argv:
        icon().save(root / "app" / "icon.png")
    if "--startup" in sys.argv:
        startup().save(root / "app" / "startup.png")
        sys.exit(0)
    p = Panel(demo)
    p.apps = {"camera": "相机"}
    import tempfile, productivity, background

    tmp = tempfile.TemporaryDirectory()
    background.UI = productivity.STATE = Path(tmp.name)
    productivity.plan_action("1", "goal", "制作一台温湿度记录仪")
    productivity.plan_action("1", "add", "检查传感器是否连接")
    productivity.plan_action("1", "add", "记录 10 组温湿度数据")
    productivity.plan_action("1", "add", "导出 CSV 文件")
    productivity.plan_action("1", "done", id=1)

    def save_screen(name):
        image = p.render()
        assert not any(box[0] == (20, 250, 310, 332) for box in p.actions), p.page
        image.save(output / (name + ".png"))

    for page, name in [
        ("首页", "home"),
        ("任务", "tasks"),
        ("快捷", "quick"),
        ("文件", "files"),
        ("更多", "modes"),
        ("拍照", "camera"),
        ("功能", "features"),
        ("屏幕操作", "gestures"),
        ("后台中心", "background"),
        ("终端", "terminal"),
        ("宠物", "pet"),
    ]:
        p.goto(page)
        save_screen(name)
    for page, name in [("目标与计划", "plans"), ("技能库", "skills"), ("自动化", "schedule")]:
        p.handle(page)
        save_screen(name)

    class DemoLive:
        active = True
        status = "请说话"
        draft = ""
        muted = video = casual = False

    p.live = DemoLive()
    p.goto("首页")
    events.extend(
        [
            dict(kind=k, text=v)
            for k, v in [
                ("assistant", "清单内容准备好了。请确认后写入工作区。"),
                ("tool", "工作区文件 · 等待确认"),
                ("user", "帮我建一个清单，写上电阻和万用表。"),
            ]
        ]
    )
    jobs.append(dict(id="7", kind="file", text='{"name":"清单.md"}', state="review"))
    p.render().save(output / "live.png")
    p.live = None
    jobs.clear()
    p.handle("drawer")
    p.render().save(output / "drawer.png")
    p.handle("attach")
    p.render().save(output / "attach.png")
    p.handle("compose")
    p.input_text = "请查询"
    p.pinyin = "ban"
    p.render().save(output / "keyboard.png")
    p.goto("首页")
    events.clear()
    events.extend(
        [
            dict(kind=k, text=v)
            for k, v in [
                (
                    "assistant",
                    "当前可用内存约 306 MiB，剩余存储 3.2 GiB，已经运行了 2 小时 17 分钟。",
                ),
                ("tool", "系统状态 · 查询完成"),
                ("user", "帮我看看内存、存储和运行时间。"),
            ]
        ]
    )
    p.render().save(output / "chat.png")
    tmp.cleanup()
