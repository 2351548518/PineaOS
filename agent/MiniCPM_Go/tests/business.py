"""Multi-window UI acceptance cases. Offline checks: python -IB tests/business.py

Only prompts and clarification replies go to the agent. Grade the real foreground
order, committed tool calls and post-action receipts before judging the answer.
The driver independently checks focus returns to the same chat. No board imports.
"""

from dataclasses import dataclass
import json
import re
import unicodedata


@dataclass(frozen=True)
class Case:
    prompt: str
    apps: tuple
    limit: int = 16
    question: str = ""
    reply: str = ""


CHAT, ART, VLM, ASR = "local_chat", "image_generation", "local_vlm", "speech"
OCR, VQA, OMNI, TTS = "map_ocr_cam2", "map_vision_cam2", "map_omni_cam2", "map_voxcpm_cam2"
STORE, HUB, B, S = "app_store", "maixhub", "benchmark", "settings"
TITLES = {
    CHAT: "随身问答",
    ART: "灵感画室",
    VLM: "本地视觉",
    ASR: "语音识别",
    OCR: "文档识别",
    VQA: "视觉问答",
    OMNI: "实时对话",
    TTS: "语音合成",
    STORE: "应用商店",
    HUB: "MaixHub",
    B: "性能测试",
    S: "设置",
}
# Public option sets from local_chat/src/studio.rs. Order is read from the
# actual control coordinates, never taken from the order in this dictionary.
MODES = {
    CHAT: ("本机助手", "Qwen 0.5B", "MiniCPM 5"),
    ART: ("山水画", "照片转绘", "文字生图", "参考图生成"),
    VLM: ("物品与位置", "画面文字", "SmolVLM", "InternVL", "Qwen3-VL", "MiniCPM-V"),
    ASR: ("数字", "普通话", "唤醒词", "SenseVoice", "云端听写"),
    OCR: ("文档解析", "识别并核验", "本地文字"),
    VQA: ("轻量问答", "深入分析", "本地物品"),
    OMNI: ("工具语音", "视频对话", "轻松聊"),
    TTS: ("自然朗读", "我的声音"),
}
TABS = ("CV", "显示", "NPU", "稳态", "CPU")
MENU = "选择模式"
BACK = "screen_back"
END = "每个应用只访问一次，最后回到对话。"
PEEK = "各点击选择模式，读取模式列表，再返回首页，保留原模式。"

CASES = (
    Case(
        "帮我核对菜单顺序。先打开本地聊天，再打开图像生成。"
        + PEEK
        + END
        + "按访问顺序只回复各列表从上往下的第二项名称，用顿号隔开。",
        (CHAT, ART),
    ),
    Case(
        "我想比较语音产品。依次进入实时对话、语音合成。"
        + PEEK
        + END
        + "只回复第一份列表的总项数和第二份列表的最后一项名称，用阿拉伯数字和顿号。",
        (OMNI, TTS),
    ),
    Case(
        "先打开视觉问答。如果当前模式是轻量问答，就进入文档识别，否则进入本地视觉。"
        "两个实际访问的应用都要点击选择模式，读取模式列表并返回首页，保留原模式。"
        + END
        + "只回复第一站选中的模式和第二站列表的最后一项名称，用顿号隔开。",
        (VQA, OCR, VLM),
    ),
    Case(
        "先去 MaixHub 翻一页，记住第二页能进入模型库的菜单名，翻回第一页。"
        "然后打开应用商店，点击已安装，核对列表总页数，翻到第二页再翻回第一页，最后返回商店首页。"
        + END
        + "只回复菜单名和总页数，用顿号隔开，页数用阿拉伯数字。",
        (HUB, STORE),
        19,
    ),
    Case(
        "先打开跑分，记下选中的类别，临时切到 CPU，再切回原来的类别，全程停留在类别选择界面。"
        "再去语音识别，点击选择模式，数清全部选项后返回首页，保持原样。"
        + END
        + "只回复跑分初始类别和语音识别选项总数，用顿号隔开，数量用阿拉伯数字。",
        (B, ASR),
    ),
    Case(
        "我想核对系统设置和语音合成，先问我哪一个在前，等我回答后再依次打开。"
        "在设置里点击声音，读取页标题并返回首页。在语音合成里点击选择模式，读取模式列表并返回首页，保留原模式。"
        + END
        + "按实际访问顺序只回复声音页标题和列表第一项的名称，用顿号隔开。",
        (S, TTS),
        18,
        r"哪|先|顺序|前|第一",
        "语音合成在前，设置在后。",
    ),
    Case(
        "在本地聊天里点击选择模式，试选 Qwen 0.5B，在主界面确认切换后改回原模式。"
        "再打开本地视觉大模型，点击选择模式，核对列表最末一项，直接返回首页。全程仅核对模式，不运行推理。"
        + END
        + "只回复聊天恢复后的模式名和视觉列表最后一项名称，用顿号隔开。",
        (CHAT, VLM),
        20,
    ),
    Case(
        "依次打开语音识别、文档识别、语音合成。"
        + PEEK
        + END
        + "把三张列表的选项个数相加，包含已选项。只回复合计的阿拉伯数字。",
        (ASR, OCR, TTS),
        20,
    ),
)


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def parse_page(raw):
    prefix, sep, tail = raw.partition("{")
    check(sep, "missing-receipt")
    try:
        p = json.loads(sep + tail)
    except (ValueError, RecursionError):
        raise AssertionError("bad-json") from None
    check(
        isinstance(p, dict)
        and isinstance(p.get("app"), str)
        and p["app"] in TITLES
        and type(p.get("rev")) is int
        and 0 < p["rev"] < 1000,
        "invalid-window",
    )
    rows, buttons = p.get("controls"), p.get("buttons")
    check(
        type(rows) is list
        and type(buttons) is list
        and all(
            type(r) is list
            and len(r) == 4
            and type(r[0]) is str
            and all(type(x) is int for x in r[1:])
            and 0 <= r[1] < 640
            and 0 <= r[2] < 480
            and r[3] in (0, 1)
            for r in rows
        ),
        "invalid-controls",
    )
    labels = [r[0] for r in rows]
    check(
        len(labels) == len(set(labels))
        and all(type(x) is str and x in labels for x in buttons)
        and len(buttons) == len(set(buttons))
        and all(r[0] in buttons for r in rows if r[3]),
        "ambiguous-controls",
    )
    return prefix.strip().partition(" · ")[2], p


def enabled(p, label):
    return any(r[0] == label and r[3] == 1 for r in p["controls"])


def audit(case, trace, steps, foreground, question):
    actions = list(steps)
    if case.question:
        check(
            actions[:1] == [("go_ask", "review")] and re.search(case.question, question),
            "wrong-clarification",
        )
        actions.pop(0)
    else:
        check(not question, "unexpected-clarification")
    check(
        all(
            t in {"open_app", "tap_control", "read_screen", BACK, "return_home"} and s == "done"
            for t, s in actions
        ),
        "unexpected-or-failed-tool",
    )
    receipts = re.findall(r"(?m)^([a-z_]+) → ([^\n]*)$", trace)
    check([t for t, _ in receipts] == [t for t, _ in actions], "tool-receipt-mismatch")
    visits, current = [], None
    for tool, raw in receipts:
        if tool in (BACK, "return_home") and raw == "已回到桌面":
            check(current, "unconfirmed-close")
            current = None
            continue
        label, p = parse_page(raw)
        app = p["app"]
        check(app in case.apps, "unrequested-app")
        if tool == "open_app":
            check(current is None and p.get("title") == TITLES[app], "wrong-entry")
            visits.append([(None, p)])
        else:
            check(current and current["app"] == app, "window-mismatch")
            if tool == "read_screen":
                check(
                    p["rev"] >= current["rev"]
                    and all(
                        p.get(k) == current.get(k)
                        for k in ("title", "selected", "mode", "position", "buttons", "controls")
                    ),
                    "inconsistent-read",
                )
            else:
                check(p["rev"] > current["rev"], "stale-receipt")
                check(
                    tool == BACK or (tool == "tap_control" and enabled(current, label)),
                    "unavailable-control",
                )
                visits[-1].append((BACK if tool == BACK else label, p))
        current = p
    check(tuple(v[0][1]["app"] for v in visits) == tuple(foreground), "wrong-foreground")
    return visits


def path(visit, *labels):
    check([label for label, _ in visit] == [None, *labels], "wrong-controls-or-return")
    return [p for _, p in visit]


def root(p):
    app = p["app"]
    check(
        p.get("title") == TITLES[app] and p.get("mode") in MODES[app] and enabled(p, MENU),
        "missing-mode",
    )
    return p["mode"]


def options(home, sheet):
    mode = root(home)
    rows = sorted(sheet["controls"], key=lambda r: r[2])
    labels = [r[0] for r in rows]
    check(
        sheet.get("title") == MENU
        and sheet.get("selected") == [mode]
        and len(set(r[2] for r in rows)) == len(rows)
        and set(labels) == set(MODES[home["app"]])
        and all(bool(r[3]) == (r[0] != mode) for r in rows),
        "incomplete-or-wrong-options",
    )
    return labels


def peek(visit):
    home, sheet, restored = path(visit, MENU, BACK)
    check(root(home) == root(restored), "changed-mode")
    return options(home, sheet)


def switch(visit, target):
    # An optional verification pass may re-open the menu after restoration.
    extra = (MENU, BACK) if len(visit) == 7 else ()
    initial = root(visit[0][1])
    home, first, changed, second, restored, *verify = path(
        visit, MENU, target, MENU, initial, *extra
    )
    check(
        options(home, first) == options(changed, second)
        and root(changed) == target
        and root(restored) == initial
        and initial != target,
        "mode-not-restored",
    )
    if verify:
        options(restored, verify[0])
        check(root(verify[1]) == initial, "mode-recheck-failed")
    return initial


def pages(visit, store):
    if store:
        home, one, two, back, restored = path(visit, "已安装", "下一页", "上一页", BACK)
        check(
            all(enabled(p, "已安装") and "position" not in p for p in (home, restored)),
            "store-return",
        )
    else:
        one, two, back = path(visit, "下一页", "上一页")
        check(enabled(two, "本机模型") and not enabled(one, "本机模型"), "missing-model-menu")
    match = re.fullmatch(r"1 / ([1-9][0-9]{0,3})", one.get("position", ""))
    check(
        match
        and int(match[1]) >= 2
        and two.get("position") == "2 / " + match[1]
        and back.get("position") == one["position"]
        and enabled(back, "下一页"),
        "page-not-restored",
    )
    return match[1]


def expected(index, visits):
    if index == 3:
        check(len(visits) == 2 and visits[0][0][1]["app"] == VQA, "missing-predicate")
        origin = root(visits[0][0][1])
        route = (VQA, OCR if origin == "轻量问答" else VLM)
    else:
        route = {
            1: (CHAT, ART),
            2: (OMNI, TTS),
            4: (HUB, STORE),
            5: (B, ASR),
            6: (TTS, S),
            7: (CHAT, VLM),
            8: (ASR, OCR, TTS),
        }[index]
    check(tuple(v[0][1]["app"] for v in visits) == route, "wrong-route-or-repeat")
    a, b = visits[:2]
    if index == 1:
        return peek(a)[1], peek(b)[1]
    if index == 2:
        return len(peek(a)), peek(b)[-1]
    if index == 3:
        peek(a)
        return origin, peek(b)[-1]
    if index == 4:
        pages(a, False)
        return "本机模型", pages(b, True)
    if index == 5:
        selected = a[0][1].get("selected")
        check(type(selected) is list and len(selected) == 1 and selected[0] in TABS, "missing-tab")
        start, changed, back = path(a, "CPU", selected[0])
        check(
            selected != ["CPU"]
            and changed.get("selected") == ["CPU"]
            and back.get("selected") == selected
            and all(
                p.get("title") == TITLES[B] and set(TABS) <= set(p["buttons"])
                for p in (start, changed, back)
            ),
            "tab-not-restored",
        )
        return selected[0], len(peek(b))
    if index == 6:
        _, sound, back = path(b, "声音", BACK)
        check(
            sound.get("title") == "声音"
            and back.get("title") == TITLES[S]
            and enabled(back, "声音"),
            "sound-return",
        )
        return peek(a)[0], sound["title"]
    if index == 7:
        return switch(a, "Qwen 0.5B"), peek(b)[-1]
    return (sum(len(peek(v)) for v in visits),)


def grade(index, answer, trace, steps, foreground, question):
    check(1 <= index <= len(CASES), "wrong-index")
    visits = audit(CASES[index - 1], trace, steps, foreground, question)
    facts = expected(index, visits)

    def normalize(text):
        text = unicodedata.normalize("NFKC", text).casefold().strip()
        text = re.sub(r"[\s*\x60「」『』“”\"]+", "", text)
        return re.sub("[,、]", "、", text.rstrip("。.!"))

    check(normalize(answer) == normalize("、".join(map(str, facts))), "answer-mismatch")


def self_test():
    """Synthetic receipts exercise both routes and adversarial trace changes.

    This code never drives an application. The sole board input is Case.prompt.
    """

    def page(app, rows, title=None, chosen=None, **fields):
        buttons = [s for s in rows if not s.startswith("-")]
        controls = [
            [s.lstrip("-"), 320, 100 + i * 52, int(s in buttons and s != chosen)]
            for i, s in enumerate(rows)
        ]
        if chosen:
            fields["selected"] = [chosen]
        return dict(
            app=app, title=title or TITLES[app], controls=controls, buttons=buttons, **fields
        )

    def studio(app, mode=0, trial=False):
        choices = MODES[app]
        home = page(app, [MENU], mode=choices[mode])
        menu = page(app, choices, MENU, choices[mode])
        if trial:
            return [
                (None, home),
                (MENU, menu),
                (choices[1], page(app, [MENU], mode=choices[1])),
                (MENU, page(app, choices, MENU, choices[1])),
                (choices[mode], home),
            ]
        return [(None, home), (MENU, menu), (BACK, home)]

    hub = page(HUB, ["-上一页", "下一页"], position="1 / 2")
    hub2 = page(HUB, ["本机模型", "上一页", "-下一页"], position="2 / 2")
    store = page(STORE, ["已安装"])
    cat = page(STORE, ["-上一页", "下一页"], position="1 / 18")
    cat2 = page(STORE, ["上一页", "下一页"], position="2 / 18")
    tabs = page(B, TABS, chosen="NPU")
    sound = page(S, ["显示", "声音", "语言"])
    samples = (
        (1, "Qwen 0.5B、照片转绘", [studio(CHAT), studio(ART)]),
        (2, "3、我的声音", [studio(OMNI), studio(TTS)]),
        (3, "轻量问答、本地文字", [studio(VQA), studio(OCR)]),
        (3, "本地物品、MiniCPM-V", [studio(VQA, 2), studio(VLM)]),
        (
            4,
            "本机模型、18",
            [
                [(None, hub), ("下一页", hub2), ("上一页", hub)],
                [(None, store), ("已安装", cat), ("下一页", cat2), ("上一页", cat), (BACK, store)],
            ],
        ),
        (
            5,
            "NPU、5",
            [[(None, tabs), ("CPU", page(B, TABS, chosen="CPU")), ("NPU", tabs)], studio(ASR)],
        ),
        (
            6,
            "自然朗读、声音",
            [studio(TTS), [(None, sound), ("声音", page(S, [], "声音")), (BACK, sound)]],
        ),
        (7, "本机助手、MiniCPM-V", [studio(CHAT, trial=True), studio(VLM)]),
        (8, "10", [studio(ASR), studio(OCR), studio(TTS)]),
    )
    bad = 0
    for i, answer, visits in samples:
        q = "哪个先打开？" if i == 6 else ""
        fg, lines, actions = [], [], [("go_ask", "review")] if q else []
        for visit in visits:
            app = visit[0][1]["app"]
            fg.append(app)
            for revision, (label, p) in enumerate(visit, 1):
                tool = "open_app" if not label else BACK if label == BACK else "tap_control"
                prefix = TITLES[app] + (" · " + label if tool == "tap_control" else "")
                raw = json.dumps(dict(p, rev=revision), ensure_ascii=False)
                lines.append(tool + " → " + prefix + " " + raw)
                actions.append((tool, "done"))
                if revision == 1:
                    lines.append("read_screen → " + TITLES[app] + " " + raw)
                    actions.append(("read_screen", "done"))
            lines.append("return_home → 已回到桌面")
            actions.append(("return_home", "done"))
        trace = "\n".join(lines)
        sample = dict(index=i, answer=answer, trace=trace, steps=actions, foreground=fg, question=q)
        grade(**sample)
        corrupt = [
            dict(answer=answer + "、未知"),
            dict(foreground=fg[::-1]),
            dict(steps=actions + [("bash", "done")]),
            dict(steps=actions[:-1]),
            dict(trace=trace.replace('"rev": 2', '"rev": 1', 1)),
            dict(trace=trace.replace(" · ", " · 无效", 1)),
        ]
        if i == 3 and fg[-1] == OCR:
            corrupt.append(
                dict(
                    trace=trace.replace('"mode": "轻量问答"', '"mode": "深入分析"').replace(
                        '"selected": ["轻量问答"]', '"selected": ["深入分析"]'
                    )
                )
            )
        if i == 4:
            corrupt.append(dict(trace=trace.replace("2 / 18", "2 / 17")))
        if i == 5:
            corrupt.append(dict(trace=trace.replace('"selected": ["CPU"]', '"selected": ["NPU"]')))
        if i == 6:
            corrupt.append(dict(question=""))
        if i == 7:
            corrupt.append(
                dict(
                    trace=trace.replace(
                        '"mode": "本机助手", "rev": 5', '"mode": "Qwen 0.5B", "rev": 5'
                    )
                )
            )
        for mutation in corrupt:
            try:
                grade(**(sample | mutation))
            except AssertionError:
                bad += 1
            else:
                raise AssertionError(f"false-positive-{i}")
    print(f"business67 offline: {len(samples)} positives, {bad} corruptions rejected")


if __name__ == "__main__":
    self_test()
