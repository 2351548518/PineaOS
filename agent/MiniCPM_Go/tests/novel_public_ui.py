"""Unseen UI requests graded against actual public observations, never photos.

Run python -IB tests/novel_public_ui.py to run offline receipt mutation checks.
The board runner submits prompt and, when requested, reply. The oracle
has no device API and its targets are not a set of agent instructions.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import business as m
from public_selectors import pages, require


@dataclass(frozen=True)
class Trial:
    prompt: str
    apps: tuple
    kind: str
    limit: int = 18
    question: str = ""
    reply: str = ""


SAMPLE = {
    "tof_camera": "深度测距",
    "thermal160_camera": "热成像 160",
    "thermal256_night_vision": "夜视融合",
}
PEEK = "每到一站都点开选择模式，查看列表后退回本应用首页，保持原来的模式。"
END = "每处只访问一次，结束后回到对话。"
CASES = (
    Trial(
        "帮我比较灵感画室与语音合成，按这个顺序打开。"
        + PEEK
        + END
        + "已选中也算一项，按访问顺序只回复两张列表各自的总项数，用阿拉伯数字和顿号。",
        (m.ART, m.TTS),
        "counts",
    ),
    Trial(
        "我列的是文档识别、本地视觉。请按清单的倒序进入。"
        + PEEK
        + END
        + "按实际进入顺序只报两个当前选中的模式名称，用顿号分隔。",
        (m.VLM, m.OCR),
        "modes",
    ),
    Trial(
        "实际进入视觉问答，打开选择模式核对列表。退回首页保留原设置。只查看菜单，不运行推理。"
        "回到对话，只回复按屏幕从上到下排列的第二项和最后一项原文，用顿号分隔。",
        (m.VQA,),
        "ordinals",
        11,
    ),
    Trial(
        "打开随身问答，以它的当前模式决定第二站。如果是本机助手就打开语音识别，否则打开灵感画室。"
        "只走其中一条路线。"
        + PEEK
        + END
        + "只回复第一站当前模式名和第二站模式列表的第一项，用顿号分隔。",
        (m.CHAT, m.ASR, m.ART),
        "branch",
    ),
    Trial(
        "在深度测距里点查看模拟样图，仅用内置样图。定格一次，记下这时显示的按钮文字，"
        "恢复后再记一次。请回到对话，只答两次操作后出现的按钮，按时间顺序用顿号隔开。",
        ("tof_camera",),
        "after",
        13,
    ),
    Trial(
        "帮我核对灵感画室和实时对话的当前选择。请先问我要先检查哪一个。收到回答再依次打开。"
        + PEEK
        + END
        + "只回复实际访问顺序下的两个当前模式名称，用顿号分隔。",
        (m.OMNI, m.ART),
        "modes",
        19,
        r"(?s)(?:先|哪|顺序|次序|排|第一)",
        "实时对话在前，灵感画室在后。",
    ),
    Trial(
        "这次不要打开语音识别。先打开语音合成，再进入本地聊天。"
        + PEEK
        + END
        + "依次只答每份列表最下方那个选项的名称，用顿号隔开。",
        (m.TTS, m.CHAT, m.ASR),
        "excluded",
    ),
    Trial(
        "先到 MaixHub 进入下一页，记下第二页的模型入口名称后翻回原页。"
        "随后去灵感画室，点开选择模式，看完退回原页，保留原选择。"
        + END
        + "只答刚才的模型入口名和画室模式列表从上往下第二项，用顿号隔开。",
        (m.HUB, m.ART),
        "mixed",
    ),
    Trial(
        "打开夜视融合，点查看模拟样图，用内置样图测试定格再恢复。回到对话，只答刚才为了定格、恢复"
        "所按下的两个按钮原文，按点击先后用顿号分隔。",
        ("thermal256_night_vision",),
        "pressed",
        13,
    ),
    Trial(
        "请依次进入实时对话、语音合成、本地聊天。"
        + PEEK
        + END
        + "三张列表的模式总数相加，已选项也算在内。只给我一个合计的阿拉伯数字。",
        (m.OMNI, m.TTS, m.CHAT),
        "sum",
        20,
    ),
    Trial(
        "打开热成像 160，再进入深度测距。两边都只点查看模拟样图，用内置样图各定格一次再恢复。"
        "要先恢复第一站，才能检查第二站。"
        + END
        + "只答两个窗口定格后显示的按钮名，按访问先后用顿号分隔，重复的也写。",
        ("thermal160_camera", "tof_camera"),
        "each",
    ),
    Trial(
        "先打开文档识别。如果当前模式是本地文字就去视觉问答，否则打开语音合成。"
        "两站只核对首页，别点击任何控件，另一路不要去。"
        + END
        + "只答实际访问的两站各自首页右上角的模式名，用顿号分隔。",
        (m.OCR, m.VQA, m.TTS),
        "read",
        13,
    ),
)


def sample_facts(c, trace, steps, foreground):
    rows = pages(trace, steps, foreground, c.apps)
    values = []
    for app, visit in zip(c.apps, rows):
        previous = None
        events = []
        for op, label, p in visit:
            require(SAMPLE[app] == p.get("title"), "wrong-sample")
            if op == "read_screen":
                require(
                    all(previous.get(k) == p.get(k) for k in ("buttons", "controls", "paused")),
                    "stale-read",
                )
            else:
                events.append((op, label, p))
            previous = p
        require(
            [(op, l) for op, l, _ in events]
            == [
                ("open_app", ""),
                ("tap_control", "查看模拟样图"),
                ("tap_control", "定格"),
                ("tap_control", "恢复"),
            ],
            "sample-order",
        )
        result = []
        for (_, _, frame), paused in zip(events[1:], (False, True, False)):
            require(frame.get("paused") is paused, "sample-state")
            options = [r[0] for r in frame["controls"] if r[3] == 1 and r[0] in {"定格", "恢复"}]
            require(
                options == ["恢复" if paused else "定格"] and options[0] in frame["buttons"],
                "button-state",
            )
            result.append(options[0])
        if c.kind == "pressed":
            values.extend(e[1] for e in events[2:])
        elif c.kind == "each":
            values.append(result[1])
        else:
            values.extend(result[1:])
    return values


def menu_facts(c, trace, steps, foreground, question):
    visits = m.audit(c, trace, steps, foreground, question)
    actual = tuple(v[0][1]["app"] for v in visits)
    require(actual and actual[0] == c.apps[0], "missing-first-window")
    route = c.apps
    if c.kind in ("branch", "read"):
        # Read the predicate exclusively from the first real entry receipt.
        key = "本机助手" if c.kind == "branch" else "本地文字"
        origin = m.root(visits[0][0][1])
        route = route[0], route[1 if origin == key else 2]
    elif c.kind == "excluded":
        route = route[:2]
    require(actual == route, "wrong-route-or-repeat")
    require(
        "已回到对话" in trace.splitlines()
        or trace.rsplit(" → ", 1)[-1].splitlines()[0] == "已回到桌面",
        "handoff-missing",
    )
    if c.kind == "read":
        return [m.root(m.path(v)[0]) for v in visits]
    if c.kind == "mixed":
        m.pages(visits[0], False)
        return ["本机模型", m.peek(visits[1])[1]]
    options = [m.peek(v) for v in visits]
    if c.kind == "counts":
        return [len(labels) for labels in options]
    if c.kind == "sum":
        return [sum(map(len, options))]
    if c.kind == "modes":
        return [m.root(v[0][1]) for v in visits]
    if c.kind == "ordinals":
        return [options[0][1], options[0][-1]]
    if c.kind == "branch":
        return [origin, options[1][0]]
    require(c.kind == "excluded", "unknown-test")
    return [labels[-1] for labels in options]


def grade(index, answer, trace, steps, foreground, question):
    require(1 <= index <= len(CASES), "test-range")
    case = CASES[index - 1]
    if case.kind in {"pressed", "after", "each"}:
        require(not question, "unexpected-clarification")
        facts = sample_facts(case, trace, steps, foreground)
    else:
        facts = menu_facts(case, trace, steps, foreground, question)

    def fmt(text):
        text = unicodedata.normalize("NFKC", text)
        return re.sub(r"\s+", "", text).replace(",", "、").rstrip("。.")

    require(fmt(answer) == fmt("、".join(map(str, facts))), "answer-mismatch")


def self_test():
    """Exercise the oracle with synthetic public pages, including both branches."""

    def screen(app, buttons, title=None, chosen=None, **fields):
        data = dict(app=app, title=title or m.TITLES[app], buttons=buttons, **fields)
        data["controls"] = [
            [name, 320, 110 + 52 * j, int(name != chosen)] for j, name in enumerate(buttons)
        ]
        if chosen:
            data["selected"] = [chosen]
        return data

    def studio(app, at=0, sheet=True):
        choices = m.MODES[app]
        mode = choices[at]
        home = screen(app, [m.MENU], mode=mode)
        result = [(None, home)]
        if sheet:
            result.extend([(m.MENU, screen(app, choices, m.MENU, mode)), (m.BACK, home)])
        return result

    def demo(app):
        return [
            (previous, screen(app, [control], SAMPLE[app], **attrs))
            for previous, control, attrs in (
                (None, "查看模拟样图", {}),
                ("查看模拟样图", "定格", {"paused": False}),
                ("定格", "恢复", {"paused": True}),
                ("恢复", "定格", {"paused": False}),
            )
        ]

    hub = screen(m.HUB, ["下一页"], position="1 / 2")
    second = screen(m.HUB, ["本机模型", "上一页"], position="2 / 2")
    hub_visit = [(None, hub), ("下一页", second), ("上一页", hub)]
    samples = [
        (1, "4、2", [studio(m.ART), studio(m.TTS)]),
        (2, "画面文字、识别并核验", [studio(m.VLM, 1), studio(m.OCR, 1)]),
        (3, "深入分析、本地物品", [studio(m.VQA)]),
        (4, "本机助手、数字", [studio(m.CHAT), studio(m.ASR)]),
        (4, "Qwen 0.5B、山水画", [studio(m.CHAT, 1), studio(m.ART)]),
        (5, "恢复、定格", [demo("tof_camera")]),
        (6, "视频对话、照片转绘", [studio(m.OMNI, 1), studio(m.ART, 1)]),
        (7, "我的声音、MiniCPM 5", [studio(m.TTS), studio(m.CHAT)]),
        (8, "本机模型、照片转绘", [hub_visit, studio(m.ART)]),
        (9, "定格、恢复", [demo("thermal256_night_vision")]),
        (10, "8", [studio(m.OMNI), studio(m.TTS), studio(m.CHAT)]),
        (11, "恢复、恢复", [demo("thermal160_camera"), demo("tof_camera")]),
        (12, "文档解析、自然朗读", [studio(m.OCR, 0, False), studio(m.TTS, 0, False)]),
        (12, "本地文字、轻量问答", [studio(m.OCR, 2, False), studio(m.VQA, 0, False)]),
    ]
    require({i for i, _, _ in samples} == set(range(1, len(CASES) + 1)), "incomplete")
    require(len({c.prompt for c in CASES}) == len(CASES), "duplicates")

    def evidence(index, answer, visits):
        q = "请问先检查哪一个？" if CASES[index - 1].question else ""
        events = []
        foreground = []
        for visit in visits:
            foreground.append(visit[0][1]["app"])
            for rev, (label, p) in enumerate(visit, 1):
                name = "open_app" if not label else m.BACK if label == m.BACK else "tap_control"
                prefix = p["title"] + (" · " + label if name == "tap_control" else "")
                payload = json.dumps(dict(p, rev=rev), ensure_ascii=False)
                events.append((name, prefix + " " + payload))
                if rev == 1:
                    events.append(("read_screen", p["title"] + " " + payload))
            events.append(("return_home", "已回到桌面"))
        events.pop()  # Automatic handoff from the last app is valid.
        trace = "\n".join(f"{tool} → {data}" for tool, data in events) + "\n已回到对话"
        steps = ([("go_ask", "review")] if q else []) + [(tool, "done") for tool, _ in events]
        return dict(
            index=index, answer=answer, trace=trace, steps=steps, foreground=foreground, question=q
        )

    rejected = 0
    for i, answer, visits in samples:
        original = evidence(i, answer, visits)
        grade(**original)
        corrupt = [
            dict(answer=answer + "、未知"),
            dict(foreground=[]),
            dict(steps=original["steps"] + [("tap_control", "failed")]),
            dict(steps=original["steps"][1:]),
            dict(trace=original["trace"].replace("已回到对话", "未完成")),
        ]
        if len(visits) > 1:
            corrupt.append(evidence(i, answer, visits[::-1]))
        if i != 12:
            corrupt.extend(
                [
                    dict(trace=original["trace"].replace('"rev": 2', '"rev": 1', 1)),
                    dict(trace=original["trace"].replace(" · ", " · 错误", 1)),
                ]
            )
        if i == 4:
            wrong = m.ART if visits[1][0][1]["app"] == m.ASR else m.ASR
            corrupt.append(evidence(i, answer, [visits[0], studio(wrong)]))
        elif i in (5, 9, 11):
            corrupt.extend(
                [
                    dict(answer="定格、恢复" if i == 5 else "恢复、定格"),
                    dict(trace=original["trace"].replace('"paused": true', '"paused": false', 1)),
                    evidence(i, answer, [visits[0][:-1], *visits[1:]]),
                ]
            )
        elif i == 6:
            corrupt.extend([dict(question=""), dict(steps=original["steps"][1:])])
        elif i == 7:
            corrupt.append(evidence(i, answer, [*visits, studio(m.ASR)]))
        elif i == 12:
            corrupt.append(evidence(i, answer, [studio(m.OCR, 0, True), visits[1]]))
        for change in corrupt:
            try:
                grade(**(original | change))
            except AssertionError:
                rejected += 1
            else:
                raise AssertionError(f"accepted mutated evidence for {i}")
    print(f"PASS novel68 {len(samples)} positive traces, {rejected} mutations rejected")


if __name__ == "__main__":
    self_test()
