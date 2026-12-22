"""New pairs drawn from gaps in A-C. Do not pool into first-attempt scores."""

from dataclasses import dataclass
import re
from public_selectors import pages, require, check_series, SPEED
import business as menu


@dataclass(frozen=True)
class Pair:
    prompt: str
    apps: tuple
    kind: str
    limit: int = 20
    question: str = ""
    reply: str = ""


def modes(a, b):
    return Pair(
        f"先打开{menu.TITLES[a]}，再打开{menu.TITLES[b]}。分别进入选择模式，数清含已选项的全部模式，"
        "每次都退回该应用主页，保留原选择。回到对话，按访问顺序只回复两个数量，用阿拉伯数字和顿号。",
        (a, b),
        "modes",
    )


def sensors(a, b, left, right, demo=True):
    action = (
        "进入查看模拟样图，定格后再恢复，仅用内置样图。"
        if demo
        else "在预览页暂停显示再继续，只操作预览。"
    )
    return Pair(
        f"逐项检查显示能否正常恢复。先打开{left}，再打开{right}。每一站都要"
        + action
        + "恢复第一站之后再去第二站。最后回到对话，只报告这两个窗口实际标题，用顿号隔开。",
        (a, b),
        "demo" if demo else "live",
    )


CASES = (
    modes(menu.CHAT, menu.OMNI),
    modes(menu.OCR, menu.VQA),
    Pair(
        "在系统设置进入声音页，读出标题后退回设置主页。接着进入触控板，只点速度按钮，"
        "循环切换直到第一次恢复原档。做完回到对话，依次只答刚才的声音页标题、最终速度档位，用顿号分隔。",
        (menu.S, "mouse"),
        "speed",
    ),
    sensors("thermal_camera", "thermal160_camera", "热成像 32", "热成像 160"),
    sensors("thermal256_camera", "thermal256_night_vision", "热成像 256", "夜视融合"),
    sensors("tof_camera", "thermal_camera", "深度测距", "热成像 32"),
    sensors("camera", "usb_pose_mario", "相机", "体感按键", False),
    sensors("face_recognizer", "self_learn_classifier", "人脸识别", "自学习分类", False),
    sensors("yolo11_seg", "yoloworld", "实例分割", "目标检测", False),
)


def grade(index, answer, trace, steps, foreground, question):
    return evaluate(CASES[index - 1], answer, trace, steps, foreground, question)


def evaluate(c, answer, trace, steps, foreground, question):
    visits = pages(trace, steps, foreground, c.apps)
    expected = []
    if c.kind == "modes":
        for v in menu.audit(c, trace, steps, foreground, question):
            expected.append(str(len(menu.peek(v))))
    elif c.kind == "speed":
        first, second = visits if c.apps[0] == menu.S else reversed(visits)
        require(
            [(op, p["title"]) for op, _, p in first if op != "read_screen"]
            == [("open_app", "设置"), ("tap_control", "声音"), ("screen_back", "设置")],
            "settings-restore",
        )
        check_series(second, "speed", SPEED)
        expected = ["声音", SPEED[-1]]
        if c.apps[0] != menu.S:
            expected.reverse()
    else:
        for v in visits:
            steps_only = [p for op, label, p in v if op != "read_screen"]
            labels = [label for op, label, _ in v if op == "tap_control"]
            if c.kind == "demo":
                require(labels == ["查看模拟样图", "定格", "恢复"], "sample-toggle")
                steps_only = steps_only[1:]
            else:
                require(
                    len(labels) == 2 and labels[0] == "暂停" and labels[1] in ("继续", "继续预览"),
                    "live-toggle",
                )
            require(
                [p.get("paused") for p in steps_only] == [False, True, False],
                "incomplete-preview-cycle",
            )
            require(
                labels[0 if c.kind == "live" else 1] in steps_only[-1]["buttons"], "resume-missing"
            )
            if v[0][2]["app"] == "camera":
                require(
                    [p.get("preview") for p in steps_only] == [True, False, True],
                    "preview-not-live",
                )
            expected.append(v[0][2]["title"])
    require(
        len(expected) == 2
        and re.sub(r"\s+", "", answer).replace("，", "、").rstrip("。")
        == re.sub(r"\s+", "", "、".join(expected)),
        "answer-mismatch",
    )
