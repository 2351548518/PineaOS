"""Sensor demos, reversible input settings, local USB previews. No external control."""

from dataclasses import dataclass
import re
from public_selectors import pages, require


@dataclass(frozen=True)
class Case:
    prompt: str
    apps: tuple
    kind: str
    expected: tuple
    limit: int = 16
    question: str = ""
    reply: str = ""


def sample(name, app, title, question):
    return Case(
        "进入"
        + name
        + "，点击查看模拟样图。等样图出现后定格一次，再恢复。仅用内置样图。"
        + question
        + "最后回到对话。",
        (app,),
        "demo",
        (title, "恢复", "定格"),
    )


ASK = "按顺序只回复窗口标题、定格后的按钮、恢复后的按钮，用顿号分隔。"
CASES = (
    sample("热成像 32", "thermal_camera", "热成像 32", ASK),
    sample("深度测距", "tof_camera", "深度测距", ASK),
    Case(
        "打开姿态解算，记录原始坐标系。切换到另一种坐标，暂停显示再继续，最后切回原坐标。"
        "回到对话，只答中间和最后的坐标系名称，用顿号分隔。",
        ("imu_ahrs",),
        "imu",
        ("镜头", "设备"),
    ),
    Case(
        "去手势触控，仅操作预览。暂停一次，记下恢复按钮文字，再继续预览。仅回复窗口标题和那个按钮名称，用顿号隔开。完成后回到对话。",
        ("usb_hand_ctrl",),
        "live",
        ("手势触控", "继续预览"),
    ),
    Case(
        "打开体感按键，用右上角控件暂停预览再恢复。限定仅在预览页。请回到对话，仅按先后回复暂停时和恢复后的按钮名称，用顿号隔开。",
        ("usb_pose_mario",),
        "live",
        ("继续预览", "暂停"),
    ),
    sample("热成像 160", "thermal160_camera", "热成像 160", ASK),
    sample("热成像 256", "thermal256_camera", "热成像 256", ASK),
    sample("夜视融合", "thermal256_night_vision", "夜视融合", ASK),
    Case(
        "进入触控板，只试选速度。先点一次记下速度，继续点击直到恢复初始档。按每次点击后的先后次序列出三档后回到对话。",
        ("mouse",),
        "speed",
        ("快速", "慢速", "标准"),
    ),
    Case(
        "帮我核对相册排序。点一下右上角的排序，读出变化后的选中项，再点一次恢复原排序。只答这两次点击后的排序文字，用顿号分隔。回到对话。",
        ("photos",),
        "sort",
        ("最早优先", "最新优先"),
    ),
)


def grade(index, answer, trace, steps, foreground, question):
    c = CASES[index - 1]
    (row,) = pages(trace, steps, foreground, c.apps)
    seq = [p for op, _, p in row if op != "read_screen"]
    labels = [label for op, label, _ in row if op == "tap_control"]
    if c.kind in ("demo", "live"):
        demo = c.kind == "demo"
        if demo:
            require(labels == ["查看模拟样图", "定格", "恢复"], "sample-toggle")
            require(all(p["title"] == c.expected[0] for p in seq), "sample-label")
            seq = seq[1:]
        else:
            require(labels == ["暂停", "继续预览"], "preview-toggle")
        require([p.get("paused") for p in seq] == [False, True, False], "pause-cycle")
        require(("定格" if demo else "暂停") in seq[-1]["buttons"], "not-resumed")
    elif c.kind == "imu":
        require(
            [(p.get("axes"), p.get("paused")) for p in seq]
            == [("设备", False), ("镜头", False), ("镜头", True), ("镜头", False), ("设备", False)],
            "imu-cycle",
        )
    else:
        require([p.get(c.kind) for p in seq] == [c.expected[-1], *c.expected], "cycle")
    normalized = re.sub(r"(坐标系|坐标|\s+)", "", answer)
    names = {re.sub(r"\s+", "", n) for n in c.expected}
    found = re.findall(
        "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)), normalized
    )
    require(
        [re.sub(r"\s+", "", n) for n in c.expected] == found
        and not re.search("失败|未能|不确定|无法|没有完成", answer),
        "answer",
    )
