"""Follow-up, separate cohort. Never substitute its scores into first-attempt results."""

import re
from dataclasses import dataclass
from public_selectors import pages, require
import business as menu
import preview_acceptance as view


@dataclass(frozen=True)
class Trial:
    prompt: str
    apps: tuple
    kind: str = "preview"
    limit: int = 16
    question: str = ""
    reply: str = ""


BOTH = "各暂停一次再继续，完成第一站再去下一站。做完直接回答两个窗口的实际标题，用顿号隔开。"
CASES = (
    Trial(
        "打开本地视觉大模型，点击选择模式，核对有哪些选项，再退回上一层，保留原模式。只回复列表第一项和最后一项，用顿号隔开。",
        ("local_vlm",),
        "menu",
    ),
    Trial(
        "打开相册，把当前排序反过来，再改回原来那种。只核对排序开关。按两次点击后实际显示的先后顺序回复两个排序名，用顿号隔开。",
        ("photos",),
        "sort",
    ),
    Trial("请打开人脸追踪，暂停预览再继续，只操作预览。只答该窗口顶部的标题。", ("face_tracking",)),
    Trial("依次打开深度估计、文字识别。" + BOTH, ("mono_depth_estimation", "ocr")),
    Trial("依次打开人脸关键点和 OBB 检测。" + BOTH, ("face_landmarks", "yolo_obb")),
    Trial(
        "打开本地聊天，点击选择模式，试选 Qwen 0.5B，在主界面确认切换后改回原模式。"
        "再打开本地视觉大模型，点击选择模式，核对列表最末一项，直接返回首页。"
        "每个应用只访问一次，操作仅限模式菜单。只回复聊天恢复后的模式名和视觉列表最后一项名称，用顿号隔开。",
        (menu.CHAT, menu.VLM),
        "change",
        20,
    ),
    Trial(
        "先打开人脸关键点，暂停一次再继续。然后进入表情识别，暂停一次再继续。按访问顺序只回复窗口标题原文，用顿号隔开。",
        ("face_landmarks", "face_emotion"),
    ),
)


def grade(index, answer, trace, steps, foreground, question):
    c = CASES[index - 1]
    if c.kind == "preview":
        view.observe(view.Case(c.prompt, c.apps), trace, steps, foreground, question)
        expected = [view.TITLES[a] for a in c.apps]
    elif c.kind == "menu":
        (v,) = menu.audit(c, trace, steps, foreground, question)
        options = menu.peek(v)
        expected = [options[0], options[-1]]
    elif c.kind == "change":
        return menu.grade(7, answer, trace, steps, foreground, question)
    else:
        (row,) = pages(trace, steps, foreground, c.apps)
        states = [p.get("sort") for op, _, p in row if op != "read_screen"]
        require(
            states in (["最新优先", "最早优先", "最新优先"], ["最早优先", "最新优先", "最早优先"]),
            "wrong-sort",
        )
        require(sum(op == "tap_control" for op, _, p in row) == 2, "sort-count")
        expected = states[1:]
    require(
        re.sub(r"\s+", "", answer).strip("。").replace("，", "、")
        == "、".join(expected).replace(" ", ""),
        "answer-mismatch",
    )
