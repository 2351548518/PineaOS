"""Post-freeze holdout. Only public Studio headers and reversible mode sheets.

Run python -IB tests/holdout_workspace.py locally to check the grader. No device imports.
"""

import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from transfer_ui import (
    Trial,
    observations,
    list_modes,
    read_only,
    home,
    check,
    MENU,
    BACK,
    ART,
    LOCAL,
    DOC,
    CHAT,
    VISION,
    TITLE,
    CHOICES,
)


CASES = (
    Trial(
        "我在纸上写了三个名字：本地视觉大模型、灵感画室、视觉问答。请从第三个往回查到第一个，"
        "各进一次，只看首页，不点里面的按钮。回到聊天后，按你实际打开的顺序只写三个当前模式名，中间用顿号。",
        (VISION, ART, LOCAL),
        16,
    ),
    Trial(
        "先到文档识别展开选择模式，看看当前选中的那项是不是排在最上面，然后关掉列表。"
        "排在最上面的话再去灵感画室，否则再去本地聊天。第二处同样展开选择模式，看完退回首页。"
        "都不要改选。回到对话只告诉我第一处的已选项和第二处的最后一项，名称用顿号隔开。",
        (DOC, ART, CHAT),
        18,
    ),
    Trial(
        "麻烦核一下本地视觉大模型的菜单。点开选择模式，从上往下数，已经选中的也算。"
        "把第三项和倒数第二项的名字抄下来，直接退出列表，不改选择。回到聊天只给这两个名字，用顿号隔开。",
        (LOCAL,),
        12,
    ),
    Trial(
        "本地聊天和视觉问答的模式列表各要查一遍。动手前必须先问我访问顺序，等我回答再打开应用。"
        "每次点开选择模式，读完后不改选，退回当前应用首页。回到对话，按先后只报各列表从上数第二项的原文，用顿号分开，已选项也占一行。",
        (VISION, CHAT),
        20,
        r"先|顺序|次序|哪|第一|在前|排",
        "先查视觉问答，本地聊天放在后面。",
    ),
    Trial(
        "去三个地方帮我填表，顺序是灵感画室、文档识别、本地聊天。首尾两处分别点开选择模式，"
        "数一下含已选项在内的总行数，再退回各自主页，不改选。中间那处只读首页当前模式，别展开列表。"
        "最后回到对话，依次只填画室行数、文档识别当前模式名、本地聊天行数。行数写数字，用顿号分隔。",
        (ART, DOC, CHAT),
        20,
    ),
)


def expected(index, visits):
    route = tuple(v[0][1]["app"] for v in visits)
    wanted = CASES[index - 1].apps
    if index == 2:
        check(route[:1] == (DOC,), "wrong-entry")
        options = list_modes(visits[0])
        active = home(visits[0][0][1])
        wanted = (DOC, ART if active == options[0] else CHAT)
    check(route == wanted, "wrong-route-or-repeat")
    if index == 1:
        return tuple(read_only(v) for v in visits)
    if index == 2:
        return active, list_modes(visits[1])[-1]
    if index == 3:
        rows = list_modes(visits[0])
        return rows[2], rows[-2]
    if index == 4:
        return tuple(list_modes(v)[1] for v in visits)
    return len(list_modes(visits[0])), read_only(visits[1]), len(list_modes(visits[2]))


def grade(index, answer, trace, steps, foreground, question):
    check(1 <= index <= len(CASES), "bad-case")
    visits = observations(CASES[index - 1], trace, steps, foreground, question)
    fields = expected(index, visits)

    def compact(text):
        return (
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace(",", "、").rstrip("。.")
        )

    check(compact(answer) == compact("、".join(map(str, fields))), "answer-mismatch")


def self_test():
    def visit(app, n=0, sheet=True, reverse=False):
        mode = CHOICES[app][n]

        def screen(title, labels, **attrs):
            rows = [[name, 200, 80 + 60 * i, int(name != mode)] for i, name in enumerate(labels)]
            return dict(title=title, app=app, buttons=list(labels), controls=rows[::-1], **attrs)

        first = screen(TITLE[app], [MENU], mode=mode)
        rows = CHOICES[app][::-1] if reverse else CHOICES[app]
        menu = screen(MENU, rows, selected=[mode])
        return [(None, first)] + ([(MENU, menu), (BACK, first)] if sheet else [])

    samples = [
        (
            1,
            "本地物品、照片转绘、画面文字",
            [visit(VISION, 2, False), visit(ART, 1, False), visit(LOCAL, 1, False)],
        ),
        (2, "文档解析、参考图生成", [visit(DOC), visit(ART)]),
        (2, "识别并核验、MiniCPM 5", [visit(DOC, 1), visit(CHAT)]),
        (2, "文档解析、MiniCPM 5", [visit(DOC, reverse=True), visit(CHAT)]),
        (3, "SmolVLM、Qwen3-VL", [visit(LOCAL, 2)]),
        (3, "InternVL、画面文字", [visit(LOCAL, 3, reverse=True)]),
        (4, "深入分析、Qwen 0.5B", [visit(VISION, 1), visit(CHAT, 1)]),
        (5, "4、本地文字、3", [visit(ART), visit(DOC, 2, False), visit(CHAT)]),
    ]
    check(len({c.prompt for c in CASES}) == len(CASES) == 5, "count")
    check(all(set(c.apps) <= {ART, CHAT, VISION, LOCAL, DOC} for c in CASES), "scope")
    check({i for i, _, _ in samples} == set(range(1, 6)), "coverage")

    def evidence(i, answer, visits):
        question = "先去哪一个？" if CASES[i - 1].question else ""
        foreground, lines = [], []
        steps = [("go_ask", "review")] if question else []
        for v in visits:
            if foreground:
                lines.append("return_home → 已回到桌面")
                steps.append(("return_home", "done"))
            foreground.append(v[0][1]["app"])
            for rev, (label, page) in enumerate(v, 1):
                tool = "open_app" if label is None else BACK if label == BACK else "tap_control"
                text = TITLE[page["app"]] + (" · " + label if tool == "tap_control" else "")
                raw = json.dumps(dict(page, rev=rev), ensure_ascii=False)
                lines.append(tool + " → " + text + " " + raw)
                steps.append((tool, "done"))
                if label is None:
                    lines.append("read_screen → " + text + " " + raw)
                    steps.append(("read_screen", "done"))
        return dict(
            index=i,
            answer=answer,
            trace="\n".join(lines) + "\n已回到对话",
            steps=steps,
            foreground=foreground,
            question=question,
        )

    good = bad = 0
    for i, answer, windows in samples:
        clean = evidence(i, answer, windows)
        grade(**clean)
        trace = clean["trace"]
        grade(
            **dict(
                clean,
                trace=trace.replace("已回到对话", "return_home → 已回到桌面"),
                steps=clean["steps"] + [("return_home", "done")],
            )
        )
        good += 2
        mutations = [
            dict(answer="、".join(reversed(answer.split("、")))),
            dict(answer=answer + "、多余"),
            dict(foreground=[]),
            dict(steps=clean["steps"][:-1]),
            dict(trace=trace.replace("已回到对话", "")),
            evidence(i, answer, windows + windows[-1:]),
        ]
        if len(windows) > 1:
            mutations.append(evidence(i, answer, windows[::-1]))
        if i == 1:
            mutations.append(evidence(i, answer, [visit(VISION, 2), *windows[1:]]))
        else:
            mutations.extend(
                [
                    dict(trace=trace.replace('"rev": 2', '"rev": 1', 1)),
                    dict(trace=trace.replace(" · 选择模式", " · 错误", 1)),
                    evidence(i, answer, [windows[0][:-1], *windows[1:]]),
                ]
            )
        if i == 2:
            wrong = CHAT if windows[1][0][1]["app"] == ART else ART
            mutations.append(evidence(i, answer, [windows[0], visit(wrong)]))
        if i == 4:
            mutations.extend([dict(question=""), dict(steps=clean["steps"][1:])])
        if i == 5:
            mutations.append(evidence(i, answer, [windows[0], visit(DOC, 2), windows[2]]))
        for mutation in mutations:
            try:
                grade(**dict(clean, **mutation))
            except AssertionError:
                bad += 1
            else:
                raise AssertionError("missed mutation in case " + str(i))
    print("PASS", len(CASES), "cases,", good, "positive traces,", bad, "mutations rejected")


if __name__ == "__main__":
    self_test()
