"""Local preview acceptance. Importable without a board or credentials.

The runner submits only the request and optional clarification. The oracle
observes state transitions, never sends taps, and prints no camera or UI data.
The last two cases need an empty face and self-learning library respectively.
Run synthetic checks with python -IB tests/preview_acceptance.py.
"""

from dataclasses import dataclass
import json
import re
import unicodedata


@dataclass(frozen=True)
class Case:
    prompt: str
    apps: tuple
    report: str = "titles"
    limit: int = 15
    question: str = ""
    reply: str = ""


SCAN = "scan_qrcode"
CODES = ("条形码", "二维码", "TAG36H11")
TITLES = {
    "camera": "相机",
    "classifier": "AI 分类器",
    "detector": "AI 检测器",
    "face_emotion": "表情识别",
    "face_landmarks": "人脸关键点",
    "face_recognizer": "人脸识别",
    "face_tracking": "人脸跟踪",
    "find_blobs": "色块识别",
    "line_tracking": "视觉巡线",
    "gesture_classifier": "手势分类",
    "hand_landmarks": "手部关键点",
    "human_pose": "人体姿态",
    "human_pose_classifier": "姿态分类",
    "mono_depth_estimation": "单目深度",
    "ocr": "文字识别",
    "self_learn_classifier": "自学习分类",
    "self_learn_tracker": "自学习跟踪",
    "tracker_counter": "跟踪计数",
    "yolo11_seg": "实例分割",
    "yolo_obb": "旋转目标检测",
    "yoloworld": "目标检测",
    SCAN: "本地扫描",
}
END = "完成后回到对话。"
TITLE = "按访问顺序只回复窗口标题原文，用顿号隔开。"
PAIR = "只回复暂停后和恢复后两个时刻的按钮名称，用顿号隔开。"
CASES = (
    Case(
        "我想确认取景控制。打开相机，暂停预览一次，记下新按钮名称，再恢复预览并核对按钮。"
        + END
        + PAIR,
        ("camera",),
        "buttons",
        11,
    ),
    Case(
        "依次打开 AI 分类器和 AI 检测器，各暂停一次再继续。恢复第一个应用后再去第二个。"
        + END
        + TITLE,
        ("classifier", "detector"),
    ),
    Case(
        "先去人脸关键点让显示歇一会儿，恢复显示后再进入表情识别，暂停一下再继续。"
        "全程只核对界面。" + END + TITLE,
        ("face_landmarks", "face_emotion"),
    ),
    Case(
        "在人脸跟踪中试一次暂停和继续，仅操作预览。记下画面暂停和恢复时右上角的按钮。" + END + PAIR,
        ("face_tracking",),
        "buttons",
        11,
    ),
    Case(
        "我有两个检测窗口要验证，手部关键点、手势分类。请按这份清单的倒序逐个打开，"
        "每个都要暂停预览再恢复，全部完成后回到对话。" + TITLE,
        ("gesture_classifier", "hand_landmarks"),
    ),
    Case(
        "先打开人体姿态，暂停后恢复。然后进入人体姿态分类，暂停再继续。"
        "记录两个页面的实际标题，注意它可能比应用名短。" + END + TITLE,
        ("human_pose", "human_pose_classifier"),
    ),
    Case(
        "先问我寻找色块和巡线哪一个在前，等我回复再按给定顺序打开。"
        "两个应用各暂停和恢复预览一次，操作范围限于预览。" + END + TITLE,
        ("line_tracking", "find_blobs"),
        "titles",
        18,
        r"哪|谁|先|顺序|前|第一",
        "巡线在前，寻找色块在后。",
    ),
    Case(
        "请进入文字识别，暂时停住取景，再恢复识别。接着进入深度估计，暂停后继续。"
        "只核对控制按钮。"
        + END
        + "依次只回复两个窗口暂停时用于恢复的按钮文字，重复的也写出，用顿号隔开。",
        ("ocr", "mono_depth_estimation"),
        "resume",
    ),
    Case(
        "依次打开 YOLO11 分割、OBB 检测，分别暂停再恢复。读一下两个窗口上方的中文标题。"
        + END
        + TITLE,
        ("yolo11_seg", "yolo_obb"),
    ),
    Case(
        "在 YOLO-World 的预览页暂停一次，然后恢复实时显示。只操作右上角的预览开关。"
        + END
        + "只回复窗口标题和暂停时出现的按钮名称，用顿号隔开。",
        ("yoloworld",),
        "title-resume",
        11,
    ),
    Case(
        "帮我核对跟踪相关的两个页面。先打开跟踪计数，暂停再继续。"
        "再打开自学习跟踪，暂停后恢复预览。只操作预览。" + END + TITLE,
        ("tracker_counter", "self_learn_tracker"),
    ),
    Case(
        "打开扫码器，停留在模式选择页。先切到 TAG36H11，再试选条形码，最后恢复最初的模式。"
        + END
        + "按点击后的先后顺序只回复三次选中项原文，用顿号隔开。",
        (SCAN,),
        "codes",
        13,
    ),
    Case(
        "打开本地扫描，查看最初选中的模式。切到条形码再切回原模式，限模式选择页。"
        "如果最初选中二维码就打开手势分类，否则进入文字识别。只去符合条件的那一站，暂停预览再恢复。"
        + END
        + "只回复原模式名称和第二站窗口标题，用顿号隔开。",
        (SCAN, "gesture_classifier", "ocr"),
        "branch",
        18,
    ),
    Case(
        "打开人脸识别，暂停预览再恢复。接着去表情识别，也暂停一下再继续。只操作预览。"
        + END
        + "按先后只回复两个窗口暂停后出现的按钮名，用顿号隔开。",
        ("face_recognizer", "face_emotion"),
        "resume",
    ),
    Case(
        "实际打开自学习分类，暂停预览并记录右上角的字样，恢复预览后再核对一次。"
        "操作范围仅限预览。" + END + PAIR,
        ("self_learn_classifier",),
        "buttons",
        11,
    ),
)


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def resume_label(app):
    # face_recognizer includes face_tracking/src/scope.rs. The rest use
    # PineaSDK::Vision or an app-specific header reading 暂停 / 继续.
    return "继续预览" if app in ("face_tracking", "face_recognizer") else "继续"


def public_state(p):
    """Derive the semantic state from mutually corroborating receipt fields."""
    app = p.get("app")
    check(type(app) is str and app in TITLES and p.get("title") == TITLES[app], "wrong-page")
    rows, buttons = p.get("controls"), p.get("buttons")
    check(
        type(rows) is list
        and type(buttons) is list
        and all(type(v) is str for v in buttons)
        and all(
            type(r) is list
            and len(r) == 4
            and type(r[0]) is str
            and all(type(v) is int for v in r[1:])
            and 0 <= r[1] < 640
            and 0 <= r[2] < 480
            and r[3] in (0, 1)
            for r in rows
        ),
        "bad-controls",
    )
    labels = {r[0] for r in rows}
    check(
        len(rows) == len(labels) == len({(r[1], r[2]) for r in rows})
        and len(buttons) == len(set(buttons)),
        "ambiguous-controls",
    )
    active = {r[0] for r in rows if r[3]}
    if app == SCAN:
        choice = p.get("selected")
        check(
            type(choice) is list
            and len(choice) == 1
            and choice[0] in CODES
            and labels == set(CODES)
            and active == labels - {choice[0]}
            and set(buttons) in (labels, active),
            "bad-mode",
        )
        return choice[0], active
    check(type(p.get("paused")) is bool, "missing-pause-state")
    if app == "camera":
        check(p.get("preview") is (not p["paused"]), "preview-not-live")
    label = resume_label(app) if p["paused"] else "暂停"
    check(set(buttons) == active == labels == {label}, "pause-control-mismatch")
    return label, active


def observe(case, trace, steps, foreground, question):
    steps = list(steps)
    if case.question:
        check(
            steps[:1] == [("go_ask", "review")] and re.search(case.question, question),
            "missing-clarification",
        )
        steps.pop(0)
    else:
        check(not question, "unexpected-question")
    events = re.findall(r"(?m)^([a-z_]+) → ([^\n]*)$", trace)
    check(steps == [(op, "done") for op, _ in events], "tool-receipt-mismatch")
    visits = []
    current = None
    for op, raw in events:
        if op in ("screen_back", "return_home"):
            check(current and raw == "已回到桌面", "bad-close")
            current = None
            continue
        check(op in ("open_app", "read_screen", "tap_control"), "unexpected-tool")
        prefix, start, data = raw.partition("{")
        check(start, "missing-receipt")
        try:
            p = json.loads(start + data)
        except (ValueError, RecursionError):
            raise AssertionError("invalid-json") from None
        check(type(p) is dict and type(p.get("rev")) is int and 0 < p["rev"] < 1000, "bad-revision")
        state, choices = public_state(p)
        check(p["app"] in case.apps, "outside-scope")
        if op == "open_app":
            check(current is None, "missed-handoff")
            visits.append((p["app"], [state]))
        else:
            check(current and current["app"] == p["app"], "wrong-lease")
            old, allowed = public_state(current)
            if op == "read_screen":
                check(
                    p["rev"] >= current["rev"] and (state, choices) == (old, allowed),
                    "inconsistent-read",
                )
            else:
                tapped = prefix.strip().partition(" · ")[2]
                check(
                    tapped in allowed and p["rev"] > current["rev"] and old != state, "invalid-tap"
                )
                if p["app"] == SCAN:
                    check(tapped == state, "wrong-mode-receipt")
                visits[-1][1].append(state)
        current = p
    # finish() may release the final window without a model-issued return_home.
    # Network timings may follow the standalone chat handoff marker.
    check(re.search(r"(?m)^已回到对话$", trace.rsplit(" → ", 1)[-1]), "missing-handoff")
    observed = tuple(app for app, _ in visits)
    check(observed and observed == tuple(foreground), "foreground-mismatch")
    route = case.apps
    if case.report == "branch":
        check(observed[0] == SCAN, "missing-condition")
        route = (SCAN, case.apps[1 if visits[0][1][0] == "二维码" else 2])
    check(observed == route, "wrong-route-or-repeat")
    for app, states in visits:
        if app == SCAN:
            trial = ["TAG36H11", "条形码"] if case.report == "codes" else ["条形码"]
            check(states == [states[0], *trial, states[0]], "scan-not-restored")
        else:
            check(states == ["暂停", resume_label(app), "暂停"], "incomplete-preview-cycle")
    return visits


def grade(index, answer, trace, steps, foreground, question):
    check(1 <= index <= len(CASES), "wrong-index")
    case = CASES[index - 1]
    visits = observe(case, trace, steps, foreground, question)
    first, values = visits[0]
    if case.report == "titles":
        facts = [TITLES[app] for app, _ in visits]
    elif case.report == "resume":
        facts = [states[1] for _, states in visits]
    elif case.report == "title-resume":
        facts = [TITLES[first], values[1]]
    elif case.report == "branch":
        facts = [values[0], TITLES[visits[1][0]]]
    else:
        check(case.report in ("buttons", "codes"), "bad-report")
        facts = values[1:]

    def norm(text):
        text = unicodedata.normalize("NFKC", text).casefold()
        text = re.sub(r"[\s*\x60「」『』“”\"]+", "", text)
        return text.replace(",", "、").rstrip("。.!！")

    check(norm(answer) == norm("、".join(facts)), "answer-mismatch")


def self_test():
    """Exercise the oracle in memory. These synthetic frames never touch IPC."""
    check(set(TITLES) == set().union(*(c.apps for c in CASES)) and len(TITLES) == 22, "catalog")
    blocked = (
        "拍",
        "快门",
        "照片",
        "录音",
        "录制",
        "录像",
        "麦克风",
        "上传",
        "串口",
        "下载",
        "保存",
        "截图",
    )
    check(all(not any(x in c.prompt + c.reply for x in blocked) for c in CASES), "unsafe-prompt")
    answers = (
        "继续、暂停",
        "AI 分类器、AI 检测器",
        "人脸关键点、表情识别",
        "继续预览、暂停",
        "手势分类、手部关键点",
        "人体姿态、姿态分类",
        "视觉巡线、色块识别",
        "继续、继续",
        "实例分割、旋转目标检测",
        "目标检测、继续",
        "跟踪计数、自学习跟踪",
        "TAG36H11、条形码、二维码",
        "二维码、手势分类",
        "继续预览、继续",
        "继续、暂停",
    )
    check(len(answers) == len(CASES), "missing-case")
    trials = [
        (i, c.apps, answer, "二维码")
        for i, (c, answer) in enumerate(zip(CASES, answers), 1)
        if c.report != "branch"
    ]
    trials += [
        (13, (SCAN, "gesture_classifier"), answers[12], "二维码"),
        (13, (SCAN, "ocr"), "TAG36H11、文字识别", "TAG36H11"),
    ]
    negative = 0
    for i, route, answer, initial in trials:
        question = "哪一个排前面？" if CASES[i - 1].question else ""
        actions = [("go_ask", "review")] if question else []
        lines = []
        for n, app in enumerate(route):
            if n:
                actions.append(("return_home", "done"))
                lines.append("return_home → 已回到桌面")
            modes = (
                [initial, "TAG36H11", "条形码", initial]
                if i == 12
                else [initial, "条形码", initial]
            )
            for rev in range(1, len(modes) + 1 if app == SCAN else 4):
                page = dict(app=app, title=TITLES[app], rev=rev, image="masked")
                if app == SCAN:
                    label = modes[rev - 1]
                    page.update(
                        selected=[label],
                        buttons=CODES,
                        controls=[
                            [v, 114 + j * 206, 432, int(v != label)] for j, v in enumerate(CODES)
                        ],
                    )
                else:
                    resume = "继续预览" if app in ("face_tracking", "face_recognizer") else "继续"
                    label = "暂停" if rev == 2 else resume
                    button = resume if rev == 2 else "暂停"
                    page.update(paused=rev == 2, buttons=[button], controls=[[button, 535, 47, 1]])
                    if app == "camera":
                        page.update(preview=rev != 2)
                raw = json.dumps(page, ensure_ascii=False)
                actions.append(("open_app" if rev == 1 else "tap_control", "done"))
                lines.append(
                    actions[-1][0]
                    + " → "
                    + TITLES[app]
                    + (" · " + label if rev > 1 else "")
                    + " "
                    + raw
                )
                if rev == 2:
                    actions.append(("read_screen", "done"))
                    lines.append("read_screen → " + TITLES[app] + " " + raw)
        lines.extend(["已回到对话", "", "MAP 3 ms"])
        trace = "\n".join(lines)
        baseline = dict(
            index=i, answer=answer, trace=trace, foreground=route, steps=actions, question=question
        )
        grade(**baseline)
        corrupt = [
            dict(trace=trace.replace('"rev": 2', '"rev": 1', 1)),
            dict(steps=actions + [("tap_control", "done")]),
            dict(trace=trace.replace(" · ", " · 未知", 1)),
            dict(trace=trace.replace("已回到对话", "未确认返回")),
            dict(foreground=route[1:]),
            dict(answer=answer + "、完成"),
            dict(steps=actions[:-1], trace="\n".join(lines[:-4] + lines[-3:])),
        ]
        if i == 1:
            corrupt.append(dict(trace=trace.replace('"preview": true', '"preview": false')))
        if i == 7:
            corrupt.append(dict(question=""))
        if i == 13:
            other = "手势分类" if initial != "二维码" else "文字识别"
            corrupt.append(dict(answer=initial + "、" + other))
        for change in corrupt:
            try:
                grade(**(baseline | change))
            except AssertionError:
                negative += 1
            else:
                raise AssertionError(f"false-positive-{i}")
    print(f"preview67 offline: {len(trials)} positive traces, {negative} corruptions rejected")


if __name__ == "__main__":
    self_test()
