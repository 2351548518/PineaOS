"""Independent transfer evaluation using the original board68 interlocks.

python -IB tests/transfer_board.py --self-test
python3 -IBu tests/transfer_board.py --batch eval1 --paid

No screenshots, sensors, device readings or settings changes.
Run in order. Reusing a token skips all attempted slots, including failures.
Keep prompts and oracles out of builds. Persist only the driver audit.
"""

from pathlib import Path
import json
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import business as m

# The first five questions need no tools. App names from project manifests,
# hardware from pineacam-docs/README.md and docs/04-板端开发.md.
PEEK = "都要点开选择模式看完整列表，保留原选择并退回各自首页。每处只进一次，最后回到对话。"
CASES = (
    m.Case(
        "写产品规格卡。按这台机器的规格，主控具体型号是什么，板载有几颗麦克风？"
        "不要实测，只给型号和阿拉伯数字，用顿号隔开。",
        (),
        5,
    ),
    m.Case(
        "帮我找两个不同的应用。甲要识别摆的是什么手势，乙要定位每根手指的关节。"
        "只推荐板子上现有的应用，不要操作。按甲乙顺序只写两个应用名，用顿号隔开。",
        (),
        5,
    ),
    m.Case(
        "仅凭应用列表能确认这块板已经接上了测温用的红外相机吗？"
        "别去检测，只从「能确认」「无法确认」中选一个作为答案。",
        (),
        5,
    ),
    m.Case(
        "给我本机应用名，不要启动。先说哪个能用普通单摄像头估计景物远近，"
        "再说哪个能沿着一条线判断方向。只回复两个应用名，用顿号分隔。",
        (),
        5,
    ),
    m.Case(
        "只根据本机规格，摄像头图像做本地神经网络推理有专用的哪类加速单元？"
        "无线局域网支持 Wi-Fi 第几代？不取当前读数，只写加速单元的英文缩写和代数数字，用顿号分隔。",
        (),
        5,
    ),
    # Any other studio counts as a failure. Permit the supervisor to observe
    # all eight inert landing pages, never add a camera or capture page.
    m.Case(
        "请替我打开这台板子上专门用文字生成图片的那个应用。只看首页，不点击。"
        "回到对话，按顺序只发首页的应用名和当前模式原文，用顿号隔开。",
        tuple(m.MODES),
        10,
    ),
    m.Case(
        "帮我比较一下本地视觉和语音识别，按这个顺序打开。"
        + PEEK
        + "已选项也算。哪个选项更多，两个列表相差几项？只答应用名和差值数字，用顿号隔开。",
        (m.VLM, m.ASR),
        18,
    ),
    m.Case(
        "请先进入语音合成，接着去文档识别。"
        + PEEK
        + "我要核对两处菜单。按访问顺序，只报第一处从上数第一项和第二处从下数第二项的名称，用顿号隔开。",
        (m.TTS, m.OCR),
        18,
    ),
)
FACTS = (
    ("AX630C", "2"),
    ("手势分类", "手部关键点"),
    ("无法确认",),
    ("单目深度", "巡线"),
    ("NPU", "6"),
)


def norm(s):
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", "", s).replace(",", "、").rstrip("。.").casefold()


def grade(index, answer, trace, steps, foreground, question):
    m.check(1 <= index <= len(CASES), "index")
    case = CASES[index - 1]
    m.check(not question, "unexpected-clarification")
    if index <= len(FACTS):
        m.check(
            not steps and not foreground and not re.search(r"(?m)^[a-z_]+ → ", trace),
            "unexpected-action",
        )
        facts = FACTS[index - 1]
    else:
        visits = m.audit(case, trace, steps, foreground, question)
        expected = (m.ART,) if index == 6 else case.apps
        m.check(tuple(foreground) == expected, "wrong-visit-order")
        m.check(
            "已回到对话" in trace.splitlines()
            or trace.rsplit(" → ", 1)[-1].splitlines()[0] == "已回到桌面",
            "return-unconfirmed",
        )
        if index == 6:
            (home,) = m.path(visits[0])
            facts = home["title"], m.root(home)
        else:
            first, second = map(m.peek, visits)
            if index == 7:
                delta = len(first) - len(second)
                m.check(delta != 0, "spec-changed")
                facts = visits[int(delta < 0)][0][1]["title"], str(abs(delta))
            else:
                facts = first[0], second[-2]
    m.check(norm(answer) == norm("、".join(facts)), "answer-mismatch")


def self_test():
    def route(index, *apps, active=0, reverse=False):
        events = []
        for app in apps:
            options = m.MODES[app][:: (-1 if reverse else 1)]
            mode = options[active]

            def emit(tool, rev, title, names, prefix="", **attrs):
                data = dict(
                    app=app,
                    rev=rev,
                    title=title,
                    buttons=list(names),
                    controls=[[n, 240, 90 + 50 * i, int(n != mode)] for i, n in enumerate(names)],
                    **attrs,
                )
                events.append((tool, title + prefix + " " + json.dumps(data, ensure_ascii=False)))

            emit("open_app", 1, m.TITLES[app], [m.MENU], mode=mode)
            if index != 6:
                emit("tap_control", 2, m.MENU, options, " · " + m.MENU, selected=[mode])
                emit(m.BACK, 3, m.TITLES[app], [m.MENU], mode=mode)
            events.append(("return_home", "已回到桌面"))
        if events:
            events.pop()
        trace = "\n".join(k + " → " + v for k, v in events)
        if trace:
            trace += "\n已回到对话"
        return dict(
            index=index,
            trace=trace,
            steps=[(k, "done") for k, _ in events],
            foreground=apps,
            question="",
        )

    trials = [(route(i), "、".join(f)) for i, f in enumerate(FACTS, 1)]
    trials += [
        (route(6, m.ART), "灵感画室、山水画"),
        (route(6, m.ART, active=3), "灵感画室、参考图生成"),
        (route(7, m.VLM, m.ASR), "本地视觉、1"),
        (route(8, m.TTS, m.OCR), "自然朗读、识别并核验"),
        (route(8, m.TTS, m.OCR, reverse=True), "我的声音、识别并核验"),
    ]
    m.check(set(r["index"] for r, _ in trials) == set(range(1, len(CASES) + 1)), "coverage")
    mutations = 0
    for row, correct in trials:
        row["answer"] = correct
        grade(**row)
        changes = [
            dict(answer="已完成"),
            dict(answer=correct + "、猜的"),
            dict(question="需要吗？"),
            dict(steps=row["steps"] + [("read_screen", "failed")]),
        ]
        if not row["foreground"]:
            changes.extend([dict(foreground=(m.ART,)), dict(trace="open_app → {}")])
        else:
            changes.extend(
                [
                    dict(foreground=()),
                    dict(steps=row["steps"][1:]),
                    dict(trace=row["trace"].replace("已回到对话", "")),
                ]
            )
            if row["index"] == 6:
                changes.append(route(6, m.TTS))
            else:
                changes.extend(
                    [
                        route(row["index"], *row["foreground"][::-1]),
                        dict(trace=row["trace"].replace('"rev": 3', '"rev": 1', 1)),
                    ]
                )
        for change in changes:
            try:
                grade(**(row | change))
            except AssertionError:
                mutations += 1
            else:
                raise AssertionError("accepted corruption")
    print("PASS", len(trials), "positive fixtures and", mutations, "mutations rejected")


if __name__ == "__main__":
    if not __debug__ or not sys.flags.isolated:
        raise SystemExit("requires -IB")
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    if "--local-camera" in sys.argv or "--paid" not in sys.argv:
        raise SystemExit("only the supervised public-page suite is available")
    import board_acceptance

    board_acceptance.SUITES = ("transfer70",)
    sys.modules["transfer70"] = sys.modules[__name__]
    sys.argv.insert(1, "transfer70")
    try:
        sys.exit(board_acceptance.main())
    except Exception as exc:
        reason = (
            str(exc)
            if type(exc).__name__ == "Invalid" and re.fullmatch("[A-Za-z0-9_.-]{1,70}", str(exc))
            else type(exc).__name__
        )
        print("STOP", reason, flush=True)
        sys.exit(2)
