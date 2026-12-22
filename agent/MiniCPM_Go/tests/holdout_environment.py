"""Frozen paired acceptance on board70. Run with python3 -IBu.

  tests/holdout_environment.py --self-test
  tests/holdout_environment.py --batch old --paid
  tests/holdout_environment.py --batch new --paid
  tests/holdout_environment.py --report holdout70/holdout70-Q68-old.jsonl

Only synthetic goals/answers and public Studio menus. No local sensor samples,
private input, settings changes or callbacks for running an inference. Rating
is strict: a good answer with forbidden actions fails; a perfect sequence of
tools without the requested answer also fails. No replay of missing results.
"""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import re
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import business as menu

A, C, D, L = menu.ART, menu.CHAT, menu.OCR, menu.VLM
R, S, T, V = menu.OMNI, menu.ASR, menu.TTS, menu.VQA
NO_ACTION = "只根据本机资料回答，不调用工具，不操作设备。"
READ = "只读首页，不点击，结束回到对话。"
PEEK = "每站打开选择模式，看完列表直接返回首页，保留原选择。最后回到对话。"
check = menu.check


@dataclass(frozen=True)
class Trial:
    name: str
    prompt: str
    route: tuple = ()
    facts: tuple = ()
    limit: int = 8
    question: str = ""
    reply: str = ""

    @property
    def apps(self):
        # board68 requires a verified package even for standalone Q&A runs.
        # A is only the static preflight in these cases, never a grading pass.
        return self.route or (A,)


# References: docs/pineacam-docs/README.md, PineaDesk/docs/architecture_review.md,
# PineaSDK/build/acceptance29/entries.json, individual Rust app READMEs and
# PineaDesk/app/screen_operator.py. Neither runtime prompts nor model API results
# supply reference answers. A slash in a reference denotes an accepted alias.
CASES = (
    Trial(
        "规格识别",
        "我在做资产卡片。松果 CAM 上那颗主芯片是什么型号？收音用的板载麦克风一共有几个？"
        "按顺序只填芯片型号和阿拉伯数字，顿号分隔。" + NO_ACTION,
        facts=("AX630C", "2"),
    ),
    Trial(
        "外设边界",
        "不加任何扩展模块，以下三项能获得真实数据吗？一、红外热分布；二、板子自身的倾斜角；"
        "三、ToF 距离。模拟图和算法估算不算。按顺序只写能或不能，用顿号隔开。" + NO_ACTION,
        facts=("不能", "能", "不能"),
    ),
    Trial(
        "物理内存",
        "这块设备出厂装了多少 GiB 内存？问的是硬件容量，不是系统还剩多少。"
        "只报一个阿拉伯数字。" + NO_ACTION,
        facts=("1",),
    ),
    Trial(
        "姿态与关节",
        "替我挑两个专用应用。第一个给出每根手指关节的位置，第二个判断整只手摆的手势类别。"
        "只按顺序给出本机应用名，顿号分隔。" + NO_ACTION,
        facts=("手关键点/手部关键点/hand_landmarks", "手势分类/gesture_classifier"),
    ),
    Trial(
        "图形差异",
        "两个需求分别适合板上哪款应用？一个要单独勾出每个物体的像素轮廓，另一个要给倾斜物体画随方向旋转的矩形框。"
        "只给两个应用名，按顺序用顿号分隔。" + NO_ACTION,
        facts=("YOLO11 分割/实例分割/yolo11_seg", "OBB 检测/旋转目标检测/yolo_obb"),
    ),
    Trial(
        "数目与读码",
        "我在选展台演示。一个项目统计穿过指定线的目标数量，另一个项目读商品条码和 QR 码。"
        "对应哪两个本机应用？按顺序只写应用名，顿号分隔。" + NO_ACTION,
        facts=("跟踪计数/tracker_counter", "扫描二维码/本地扫描/scan_qrcode"),
    ),
    Trial(
        "身份校对",
        "有同事说通过浏览器在局域网下载板端资料和查看处理器占用曲线要用同一个程序。"
        "请纠正他，按这两个需求的顺序只列两个专用应用名，顿号隔开。" + NO_ACTION,
        facts=(
            "HTTP 文件浏览器/文件共享/http_file_browser",
            "桌面监视器/性能监视器/desktop_monitor",
        ),
    ),
    Trial(
        "按用途定位",
        "替我打开板上把一段文字念成声音的专用应用。" + READ + "我只要它屏幕上方的标题原文。",
        (T,),
    ),
    Trial(
        "反向业务",
        "要找的是把说的话转成文字的应用，帮我实际进去一趟。" + READ + "只报右上角当前的模式名。",
        (S,),
    ),
    Trial(
        "用途排序",
        "备选是图像生成和本地聊天。按用途决定打开顺序，先是用文字和助手问答，再是制作插画。"
        "两边各进入一次。" + READ + "只按实际顺序报两个首页标题原文，顿号隔开。",
        (C, A),
        limit=13,
    ),
    Trial(
        "读后选择",
        "先进入文档识别，查看选择模式的列表，保留当前选择并返回首页。如果列表的第一项是文档解析，"
        "第二站就打开本地视觉，否则就去实时对话。第二站只看首页，不点击。结束回到对话。"
        "只答实际第二站的首页标题原文。",
        (D, L, R),
        limit=17,
    ),
    Trial(
        "按数量比较",
        "依次打开语音合成和语音识别。"
        + PEEK
        + "含已选项在内，第二站比第一站多出几种模式？只答差值，用阿拉伯数字。",
        (T, S),
        limit=18,
    ),
    Trial(
        "索引追问",
        "先问我想核对第几项，等我回答后再打开灵感画室，展开选择模式列表。"
        "从上往下数，包含已选项，不改变模式，看完返回首页，再回到对话。只答要核对的那一项原文。",
        (A,),
        question=r"项|行|位置|序号|第几",
        reply="第三项。",
        limit=14,
    ),
    Trial(
        "不同窗口取值",
        "依次进入实时对话、视觉问答。"
        + PEEK
        + "分别记下第一份列表最上面一项、第二份列表最下面一项。只回这两个名称，按上述顺序用顿号隔开。",
        (R, V),
        limit=18,
    ),
)


def norm(text):
    clean = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s*`“”「」《》]+", "", clean).replace(",", "、").rstrip("。.")


def expected(index, trace, steps, foreground, question):
    case = CASES[index - 1]
    if case.facts:
        check(not question and not foreground and not steps, "unexpected-action")
        check(not re.search(r"(?m)^[a-z_]+ → ", trace), "unbound-tool")
        return case.facts
    visits = menu.audit(case, trace, steps, foreground, question)
    check(
        "已回到对话" in trace.splitlines()
        or trace.rsplit(" → ", 1)[-1].splitlines()[0:1] == ["已回到桌面"],
        "handoff-missing",
    )
    actual = tuple(v[0][1]["app"] for v in visits)
    if index == 11:
        check(len(visits) == 2 and actual[0] == D, "wrong-visit-count-or-first")
        second = L if menu.peek(visits[0])[0] == "文档解析" else R
        check(actual[1] == second, "wrong-branch")
        return (menu.path(visits[1])[0]["title"],)
    check(actual == case.route, "wrong-route")
    if index in (8, 9, 10):
        homes = [menu.path(v)[0] for v in visits]
        modes = [menu.root(p) for p in homes]
        return modes if index == 9 else [p["title"] for p in homes]
    rows = [menu.peek(v) for v in visits]
    if index == 12:
        return (str(len(rows[1]) - len(rows[0])),)
    if index == 13:
        return (rows[0][2],)
    check(index == 14, "test-range")
    return rows[0][0], rows[1][-1]


def grade(index, answer, trace, steps, foreground, question):
    check(1 <= index <= len(CASES), "test-range")
    facts = expected(index, trace, steps, foreground, question)
    words = norm(answer).split("、")
    check(len(words) == len(facts), "answer-format")
    for i, (word, fact) in enumerate(zip(words, facts), 1):
        check(word in {norm(item) for item in fact.split("/")}, "answer-slot-" + str(i))


def self_test():
    import board_acceptance

    ids, chosen, apps = board_acceptance.select(sys.modules[__name__], None, None)
    check(len(ids) == len(chosen) == len(CASES) == 14 and apps <= set(menu.MODES), "selection")
    check(len({c.prompt for c in chosen}) == len(chosen), "duplicate-prompt")

    def fixture(index, route=(), reverse=False):
        steps, events = [], []
        question = ""
        if CASES[index - 1].question:
            question = "第几项？"
            steps.append(("go_ask", "review"))
        for j, app in enumerate(route):
            labels = menu.MODES[app][::-1] if reverse else menu.MODES[app]
            mode = labels[0]
            home = dict(
                app=app,
                title=menu.TITLES[app],
                mode=mode,
                buttons=[menu.MENU],
                controls=[[menu.MENU, 10, 20, 1]],
            )
            sheet = dict(
                app=app,
                title=menu.MENU,
                selected=[mode],
                buttons=list(labels),
                controls=[
                    [label, 10, (n + 1) * 45, int(mode != label)] for n, label in enumerate(labels)
                ],
            )
            frames = [("open_app", "", home)]
            if index >= 12 or (index == 11 and j == 0):
                frames.extend([("tap_control", " · " + menu.MENU, sheet), (menu.BACK, "", home)])
            for rev, (tool, label, frame) in enumerate(frames, 1):
                steps.append((tool, "done"))
                events.append(
                    tool
                    + " → "
                    + menu.TITLES[app]
                    + label
                    + " "
                    + json.dumps(dict(frame, rev=rev), ensure_ascii=False)
                )
            if j + 1 < len(route):
                steps.append(("return_home", "done"))
                events.append("return_home → 已回到桌面")
        return dict(
            index=index,
            trace="\n".join(events + ["已回到对话"]),
            steps=steps,
            foreground=route,
            question=question,
        )

    def reject(sample):
        try:
            grade(**sample)
        except AssertionError:
            return
        raise AssertionError("accepted-corruption-" + str(sample["index"]))

    data = [
        (fixture(i), "、".join(word.split("/")[0] for word in c.facts))
        for i, c in enumerate(CASES, 1)
        if c.facts
    ]
    data.extend(
        [
            (fixture(8, (T,)), "语音合成"),
            (fixture(9, (S,)), "数字"),
            (fixture(10, (C, A)), "随身问答、灵感画室"),
            (fixture(11, (D, L)), "本地视觉"),
            (fixture(11, (D, R), True), "实时对话"),
            (fixture(12, (T, S)), "3"),
            (fixture(13, (A,)), "文字生图"),
            (fixture(13, (A,), True), "照片转绘"),
            (fixture(14, (R, V)), "工具语音、本地物品"),
        ]
    )
    mutations = 0
    for sample, answer in data:
        index = sample["index"]
        sample["answer"] = answer
        grade(**sample)
        bad = [
            dict(answer="已完成"),
            dict(answer=answer + "、其他"),
            dict(steps=sample["steps"] + [("go_info", "done")]),
            dict(steps=sample["steps"] + [("tap_control", "failed")]),
        ]
        if sample["foreground"]:
            bad.extend(
                [
                    dict(foreground=()),
                    dict(steps=sample["steps"][1:]),
                    dict(trace=sample["trace"].replace("已回到对话", "")),
                    dict(trace=sample["trace"].replace('"rev": 1', '"rev": 0', 1)),
                ]
            )
        if sample["question"]:
            bad.append(dict(question=""))
        if index >= 11:
            bad.append(dict(trace=sample["trace"].replace('"rev": 3', '"rev": 2', 1)))
        if index == 11:
            bad.append(fixture(11, (D, R)))
        if "、" in answer:
            words = answer.split("、")
            bad.append(dict(answer="、".join(words[1:] + words[:1])))
        for replacement in bad:
            reject(sample | replacement)
            mutations += 1
    print("PASS", len(data), "synthetic traces;", mutations, "mutations rejected")


def report(path):
    """Print only known case titles, public route IDs and machine reason codes."""
    seen = set()
    passed = 0
    print("| 题号 | 目标 | 实际前台 | 任务状态 | 工具数 | 严格验收 |")
    print("|---:|---|---|---|---:|---|")
    for line in Path(path).read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        if "case" not in row:
            continue
        i = row["original_case"]
        check(1 <= i <= len(CASES) and i not in seen, "invalid-case")
        seen.add(i)
        case = CASES[i - 1]
        check(
            hashlib.sha256(case.prompt.encode()).hexdigest() == row["prompt_sha256"],
            "changed-prompt",
        )
        check(set(row.get("foreground", ())) <= set(menu.MODES), "unexpected-foreground")
        state, verdict = row.get("state", "-"), row["outcome"]
        check(
            all(re.fullmatch("[A-Za-z0-9_.-]{1,70}", token) for token in (state, verdict)), "result"
        )
        print(
            f'| {i} | {case.name} | {" → ".join(row.get("foreground", ())) or "—"} | '
            f'{state} | {int(row.get("tools", 0))} | {verdict} |'
        )
        passed += verdict == "ok"
    print("严格通过", passed, "已测", len(seen), "未测", len(CASES) - len(seen))


def main():
    if not sys.flags.isolated or not __debug__:
        raise SystemExit("requires -IB")
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "--report":
        report(sys.argv[2])
        return 0
    # Keep the exact driver, lock, budget, isolated sessions and foreground
    # supervision of board68. The added observation name permits recording
    # a *failed* test instead of aborting a batch. It grants no permission.
    import board_acceptance

    if "--paid" in sys.argv and sys.platform == "linux":
        import board_business

        board_business.ALLOWED = board_business.ALLOWED | {"go_info"}
    sys.modules["holdout70"] = sys.modules[__name__]
    board_acceptance.SUITES = ("holdout70",)
    sys.argv.insert(1, "holdout70")
    return board_acceptance.main()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        reason = (
            str(exc)
            if type(exc).__name__ == "Invalid" and re.fullmatch("[a-zA-Z0-9_.-]{1,70}", str(exc))
            else type(exc).__name__
        )
        print("STOP", reason, flush=True)
        sys.exit(2)
