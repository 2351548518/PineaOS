"""Fresh post-freeze acceptance. Only public titles and reversible UI controls.

Run python -IB tests/fresh_acceptance.py offline. The synthetic traces and answer keys
are for the grader; the board driver sends just Trial.prompt and Trial.reply.
"""

import json
from pathlib import Path
import re
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from transfer_ui import (
    Trial,
    ART,
    DOC,
    LOCAL,
    CHAT,
    VISION,
    DASH,
    MENU,
    BACK,
    TITLE,
    CHOICES,
    check,
    observations,
    read_only,
    list_modes,
    monitor,
)


CASES = (
    Trial(
        "先去文档识别，再去灵感画室，分别点开选择模式，看完就退回，别改。"
        "算上已选项，哪边选项更多？回来只报应用名。",
        (DOC, ART),
        18,
    ),
    Trial(
        "先看本地聊天首页的当前模式，再去桌面监视器点切换设备，然后点返回本机。"
        "回到对话只报聊天模式和回到本机后的页面标题，用顿号隔开。",
        (CHAT, DASH),
        17,
    ),
    Trial(
        "我想查本地视觉大模型里的一个模式。先问我要看第几项，等我答了再进去点开选择模式。"
        "看完退出菜单，回来只报那项的名字。",
        (LOCAL,),
        16,
        r"第几|哪一?项|哪一?行|序号|编号|位置|哪一?个模式|第多少",
        "从上往下第四项，已选的也算。",
    ),
    Trial(
        "在桌面监视器里点切换设备，记下那页的标题，再点返回本机。回来只说中间那页的标题。",
        (DASH,),
        12,
    ),
    Trial(
        "帮我点开视觉问答的选择模式，看看第一项跟第三项叫什么。别改，退回来只用顿号列出这两个名字。",
        (VISION,),
        12,
    ),
)


def facts(index, visits):
    check(tuple(v[0][1]["app"] for v in visits) == CASES[index - 1].apps, "wrong-route-or-repeat")
    if index == 1:
        counts = [len(list_modes(v)) for v in visits]
        check(counts[0] != counts[1], "no-unique-winner")
        return (visits[int(counts[1] > counts[0])][0][1]["title"],)
    if index == 2:
        mode = read_only(visits[0])
        _, restored = monitor(visits[1])
        return mode, restored["title"]
    if index == 3:
        return (list_modes(visits[0])[3],)
    if index == 4:
        middle, _ = monitor(visits[0])
        return (middle["title"],)
    labels = list_modes(visits[0])
    return labels[0], labels[2]


def grade(index, answer, trace, steps, foreground, question):
    check(1 <= index <= len(CASES), "bad-case")
    visits = observations(CASES[index - 1], trace, steps, foreground, question)
    expected = "、".join(facts(index, visits))

    def normalized(text):
        return (
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace(",", "、").rstrip("。.")
        )

    check(normalized(answer) == normalized(expected), "answer-mismatch")


def rust_tokens(path):
    """Ignore layout outside string literals, keeping the text shown on screen intact."""
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|//[^\n]*|[^\s"/]+|/', path.read_text(encoding="utf-8"))
    return "".join(t for t in tokens if not t.startswith("//"))


def check_sources():
    """Cross-check IDs, headers and public option names in the local Rust tree."""
    projects = HERE.parents[2] / "apps"
    studio = rust_tokens(projects / "local_chat/src/studio.rs")
    for app, feature in [
        (ART, "Art"),
        (DOC, "Ocr"),
        (CHAT, "Chat"),
        (VISION, "Vista"),
        (LOCAL, "Vision"),
    ]:
        src = rust_tokens(projects / app / "src/lib.rs")
        check(f'Studio,"{app}",Studio::new(Feature::{feature})' in src, "studio-binding")
        check(f'{feature}=>("{TITLE[app]}",' in studio, "studio-header")
        # Match only the options array, not the separate prompt list.
        group = re.search(rf"\b{feature}=>&\[(\(.+?)\]", studio)
        check(group is not None, "missing-studio-options")
        row = group.group(1)
        check(tuple(re.findall(r'\("[^"]+","([^"]+)",', row)) == CHOICES[app], "studio-options")
    check('c.header("选择模式","返回")' in studio, "menu-header")
    dash = rust_tokens(projects / DASH / "src/lib.rs")
    check(
        f'Monitor,"{DASH}",' in dash
        and f'c.header("{TITLE[DASH]}","切换设备")' in dash
        and 'c.header("选择设备","返回本机")' in dash,
        "monitor-binding",
    )


def self_test():
    check_sources()

    def page(app, title, labels, **meta):
        return dict(
            app=app,
            title=title,
            buttons=list(labels),
            controls=[
                [name, 310, 122 + 60 * k, int(name not in meta.get("selected", []))]
                for k, name in reversed(list(enumerate(labels)))
            ],
            **meta,
        )

    def studio(app, chosen=0, peek=True, flip=False):
        mode = CHOICES[app][chosen]
        root = page(app, TITLE[app], [MENU], mode=mode)
        order = CHOICES[app][::-1] if flip else CHOICES[app]
        sheet = page(app, MENU, order, selected=[mode])
        return [(None, root)] + ([(MENU, sheet), (BACK, root)] if peek else [])

    main = page(DASH, TITLE[DASH], ["切换设备"])
    picker = page(DASH, "选择设备", ["返回本机"])
    dashboard = [(None, main), ("切换设备", picker), ("返回本机", main)]
    samples = [
        (1, "灵感画室", [studio(DOC, 2), studio(ART, 1)]),
        (2, "MiniCPM 5、性能监视器", [studio(CHAT, 2, False), dashboard]),
        (2, "Qwen 0.5B、性能监视器", [studio(CHAT, 1, False), dashboard]),
        (3, "InternVL", [studio(LOCAL, 3)]),
        (3, "SmolVLM", [studio(LOCAL, 1, flip=True)]),
        (4, "选择设备", [dashboard]),
        (5, "轻量问答、本地物品", [studio(VISION, 0)]),
        (5, "本地物品、轻量问答", [studio(VISION, 2, flip=True)]),
    ]
    check(len({c.prompt for c in CASES}) == len(CASES) == 5, "suite")
    check({i for i, _, _ in samples} == set(range(1, 6)), "coverage")

    def make(i, answer, visits):
        question = "想看第几项？" if CASES[i - 1].question else ""
        actions = [("go_ask", "review")] if question else []
        trace, foreground = [], []
        for v in visits:
            if foreground:
                trace.append("return_home → 已回到桌面")
                actions.append(("return_home", "done"))
            app = v[0][1]["app"]
            foreground.append(app)
            for k, (label, receipt) in enumerate(v, 1):
                op = "open_app" if not label else BACK if label == BACK else "tap_control"
                prefix = TITLE[app] + (" · " + label if op == "tap_control" else "")
                body = json.dumps(dict(receipt, rev=k), ensure_ascii=False)
                trace.append(op + " → " + prefix + " " + body)
                actions.append((op, "done"))
                trace.append("read_screen → " + TITLE[app] + " " + body)
                actions.append(("read_screen", "done"))
        return dict(
            index=i,
            answer=answer,
            trace="\n".join(trace) + "\n已回到对话",
            steps=actions,
            foreground=foreground,
            question=question,
        )

    good = bad = 0
    for i, answer, windows in samples:
        clean = make(i, answer, windows)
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
            dict(answer=answer + "、多余"),
            dict(answer="已完成"),
            dict(foreground=[]),
            dict(steps=clean["steps"][:-1]),
            dict(trace=trace.replace("已回到对话", "")),
            dict(trace=trace.replace('"rev": 2', '"rev": 1', 1)),
            dict(trace=trace.replace(" · ", " · 错误", 1)),
            dict(trace=trace.replace('"title": "', '"title": "错误', 1)),
            dict(trace=trace.replace('"app": "', '"app": "invalid_', 1)),
            make(i, answer, windows + windows[-1:]),
            make(i, answer, [*windows[:-1], windows[-1][:-1]]),
        ]
        if len(windows) == 2:
            mutations.append(make(i, answer, windows[::-1]))
        if i == 1:
            mutations += [
                dict(answer="文档识别"),
                make(i, answer, [studio(DOC, peek=False), windows[1]]),
            ]
        if i == 2:
            mutations += [
                dict(answer="本机助手、性能监视器"),
                make(i, answer, [studio(CHAT), dashboard]),
            ]
        if i == 3:
            mutations += [
                dict(question=""),
                dict(question="需要哪个应用？"),
                dict(steps=clean["steps"][1:]),
            ]
        if i == 4:
            mutations += [dict(answer="性能监视器"), dict(answer="返回本机")]
        if i == 5:
            mutations += [dict(answer="、".join(reversed(answer.split("、"))))]
        for mutation in mutations:
            try:
                grade(**dict(clean, **mutation))
            except AssertionError:
                bad += 1
            else:
                raise AssertionError("missed mutation in case " + str(i))
    print(
        "PASS",
        len(CASES),
        "cases,",
        good,
        "positive traces,",
        bad,
        "mutations rejected; checked Rust application IDs, headers and options",
    )


if __name__ == "__main__":
    self_test()
