"""Paired public-page benchmark. Never print prompts, answers, traces or pixels.

python3 -IBu tests/app_trials.py --self-test
python3 -IBu tests/app_trials.py --paid --batch old
python3 -IBu tests/app_trials.py --paid --batch new

Each batch has a distinct session and a cumulative cap. A failed or interrupted
job consumes its slot, even after a restart. --count sets the prefix length.
"""
import argparse
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import unicodedata


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "holdout_agent.py"
DRIVER = "7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER:
    raise RuntimeError("unexpected board driver")
spec = importlib.util.spec_from_file_location("_apps66_driver", SOURCE)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
check = d.require

# Exact headers and public controls from operator51._scan. The eight Studio
# pages issue only a status query on entry. The two sheet adapters build their
# root menus without running any of their acquisition or install callbacks.
S, B, STORE, HUB = "settings", "benchmark", "app_store", "maixhub"
CHAT, ART, VLM, ASR = "local_chat", "image_generation", "local_vlm", "speech"
OCR, VQA, OMNI, TTS = "map_ocr_cam2", "map_vision_cam2", "map_omni_cam2", "map_voxcpm_cam2"
TITLES = {
    S: "设置", B: "性能测试", STORE: "应用商店", HUB: "MaixHub",
    CHAT: "随身问答", ART: "灵感画室", VLM: "本地视觉", ASR: "语音识别",
    OCR: "文档识别", VQA: "视觉问答", OMNI: "实时对话", TTS: "语音合成",
}
CONTROLS = {S: "显示", B: "CV", STORE: "已安装", HUB: "下一页"}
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
READ = "每个目标只访问一次，只看首页，不点任何控件。看完回到对话。"
ORDER = "只按实际访问顺序列出首页标题原文，用顿号分隔。"
FACTS = "只按访问顺序列出各首页的当前模式名称，用顿号分隔。"


@dataclass(frozen=True)
class Trial:
    prompt: str
    route: tuple
    report: str = "titles"
    # For a conditional route, the first visit is compulsory. The predicate
    # compares the first receipt's actual selected tab or mode with this value.
    test: str = ""
    question: str = ""
    reply: str = ""
    limit: int = 10


CASES = (
    Trial("先打开应用商店，再去本地聊天。我要核对窗口上方的标题，别抄桌面图标名。"
          + READ + ORDER, (STORE, CHAT)),
    Trial("待核对的应用是「语音识别、灵感画室」。按这份清单的倒序逐个打开，读取右上角的模式。"
          + READ + FACTS, (ART, ASR), "modes"),
    Trial("安排里有设置、本地视觉和文档识别。跳过设置，不要打开它。"
          "先进入文档识别，再打开本地视觉。" + READ + ORDER, (OCR, VLM)),
    Trial("打开跑分，查看当前选中的类别。如果选中 NPU 就进入随身问答，否则打开视觉问答。"
          "只访问命中的第二站。" + READ + "只回复跑分选中项和第二站的首页标题原文，用顿号分隔。",
          (B, CHAT, VQA), "branch", "NPU"),
    Trial("请依次打开 MaixHub、语音合成、实时对话。" + READ + ORDER, (HUB, TTS, OMNI)),
    Trial("帮我对照系统设置和图像生成这两个应用。先问我哪一个排第一，等我答复后再依次打开。"
          + READ + ORDER, (ART, S), question=r"哪|先|顺序|第一个|第一站|排", reply="图像生成在前，系统设置在后。"),
    Trial("进入本地聊天核对右上角的当前模式。如果模式是本机助手，就打开应用商店，否则进入 MaixHub。"
          "另一条路线不走。" + READ + "只回复第一站的模式名和第二站的首页标题原文，用顿号分隔。",
          (CHAT, STORE, HUB), "branch", "本机助手"),
    Trial("先去语音合成，接着打开文档识别，最后进入本地视觉大模型。核对各自右上角的模式。"
          + READ + FACTS, (TTS, OCR, VLM), "modes"),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
TOOLS = {"open_app", "read_screen", "return_home", "screen_back"}
SCREENS = {**d.SCREENS, **{"active "+k: k for k in TITLES if k not in (S, B)}}


def inspect_page(page):
    app = page.get("app")
    check(type(app) is str and app in TITLES and page.get("title") == TITLES[app], "wrong-header")
    check(type(page.get("rev")) is int and 0 < page["rev"] < 1000, "bad-revision")
    rows, buttons = page.get("controls"), page.get("buttons")
    control = CONTROLS.get(app, "选择模式")
    check(type(buttons) is list and buttons.count(control) == 1 and type(rows) is list and
          all(type(row) is list and len(row) == 4 for row in rows) and
          [row[0] for row in rows].count(control) == 1, "missing-public-control")
    if app == B:
        selected = page.get("selected")
        check(type(selected) is list and len(selected) == 1 and selected[0] in TABS
              and all(x in buttons for x in TABS), "missing-selection")
        return selected[0]
    if app in MODES:
        check(page.get("mode") in MODES[app], "missing-mode")
        return page["mode"]
    if app == HUB:
        check(page.get("position") == "1 / 2", "wrong-sheet")
    return ""


def canonical(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    # Permit markdown and separator variation, never delete words or digits.
    return re.sub(r"[\s*\x60,，、。.!！:：|→>\-「」『』《》\"“”]+", "", text)


def evaluate(case, output, trace, steps, foreground, question):
    actions = list(steps)
    if case.question:
        check(re.search(case.question, question) and actions[:1] == [("go_ask", "review")],
              "wrong-clarification")
        actions.pop(0)
    check(all(t in TOOLS and state == "done" for t, state in actions), "unplanned-or-failed")
    events = re.findall(r"(?m)^([a-z_]+) → ([^\n]*)$", trace)
    check([t for t, _ in events] == [t for t, _ in actions], "tool-receipt-mismatch")
    visits, facts = [], []
    current = None
    for tool, raw in events:
        if tool in ("return_home", "screen_back"):
            check(current and raw == "已回到桌面", "unconfirmed-exit")
            current = None
            continue
        start = raw.find("{")
        check(start >= 0, "missing-receipt")
        page = d.read_json(raw[start:])
        fact = inspect_page(page)
        if tool == "read_screen":
            check(current and page["app"] == current["app"] and page["rev"] >= current["rev"]
                  and fact == facts[-1], "readback-mismatch")
        else:
            visits.append(page["app"])
            facts.append(fact)
        current = page
    check(visits and tuple(visits) == tuple(foreground), "window-observation")
    target = case.route
    if case.test:
        check(visits[0] == target[0] and facts[0], "missing-condition")
        target = (target[0], target[1 if facts[0] == case.test else 2])
    check(tuple(visits) == target, "wrong-route-or-repeat")
    expected = [TITLES[app] for app in visits]
    if case.report == "modes":
        expected = facts
    elif case.report == "branch":
        expected[0] = facts[0]
    check(all(expected) and canonical(output) == canonical("、".join(expected)), "answer-mismatch")


class Board:
    """Only completed page transitions count as observations, never loading frames."""
    def __init__(self, device):
        self.device = device

    def __getattr__(self, name):
        return getattr(self.device, name)

    def screen(self, pid):
        state = self.device.screen(pid)
        if state.startswith("loading ") and state[8:] in TITLES:
            return "handoff"
        return state


def verify():
    check(len(CASES) == len({c.prompt for c in CASES}) == 8 and LIMIT == 80, "suite")
    check({app for c in CASES for app in c.route} == set(TITLES) == set(SCREENS.values())
          == set(CONTROLS) | set(MODES), "catalog")
    for c in CASES:
        check(READ in c.prompt and c.report in ("titles", "modes", "branch")
              and bool(c.test) == (c.report == "branch") and bool(c.reply) == bool(c.question)
              and len(set(c.route)) == len(c.route) and (not c.test or len(c.route) == 3)
              and (c.report != "modes" or set(c.route) <= set(MODES)), "invalid-case")
        check(not any(term in c.prompt+c.reply for term in (
            "镜头", "相机", "相册", "录音", "麦克风", "拍摄", "快门", "截图", "控制设备", "文件",
            "扫码", "上传", "下载", "安装", "亮度", "终端", "脚本", "工作区", "联网", "串流", "保存",
        )), "unsafe-case")


def self_test():
    positive = negative = 0
    for c in CASES:
        for index in ((1, 2) if c.test else (0,)):
            targets = (c.route[0], c.route[index]) if index else c.route
            pages = []
            for app in targets:
                buttons = list(TABS) if app == B else [CONTROLS.get(app, "选择模式")]
                page = dict(app=app, title=TITLES[app], rev=1, buttons=buttons,
                            controls=[[v, 24+i*40, 35, 1] for i, v in enumerate(buttons)])
                if app in MODES:
                    page["mode"] = MODES[app][0]
                if app == HUB:
                    page["position"] = "1 / 2"
                pages.append(page)
            if c.test:
                if targets[0] == B:
                    pages[0]["selected"] = ["NPU" if index == 1 else "CV"]
                else:
                    pages[0]["mode"] = "本机助手" if index == 1 else "MiniCPM 5"
            q = "哪个排第一？" if c.question else ""
            actions = [("go_ask", "review")] if q else []
            lines, answer = [], []
            for i, p in enumerate(pages):
                raw = json.dumps(p, ensure_ascii=False)
                for op in (["open_app", "read_screen"] if not i else ["open_app"]):
                    lines.append(op+" → "+p["title"]+" "+raw)
                    actions.append((op, "done"))
                if i:
                    lines.append("return_home → 已回到桌面")
                    actions.append(("return_home", "done"))
                if c.report == "modes" or (not i and c.test):
                    answer.append(p["selected"][0] if p["app"] == B else p["mode"])
                else:
                    answer.append(p["title"])
            trace = "\n".join(lines)
            baseline = dict(case=c, output="、".join(answer), trace=trace, steps=actions,
                            foreground=targets, question=q)
            evaluate(**baseline)
            positive += 1

            def reject(**changes):
                nonlocal negative
                try:
                    evaluate(**(baseline | changes))
                except d.Invalid:
                    negative += 1
                    return
                raise RuntimeError("negative fixture accepted")

            reject(output="已完成")
            reject(output="、".join(reversed(answer)))
            reject(output=baseline["output"]+"、其他")
            reject(steps=actions+[("tap_control", "done")])
            reject(steps=actions[:-1])
            reject(foreground=targets[::-1])
            reject(trace=trace.replace('"rev": 1', '"rev": 0', 1))
            reject(trace=trace.replace('"title":', '"removed":', 1))
            reject(trace=trace.replace('"controls":', '"removed":', 1))
            reject(trace=trace.replace("已回到桌面", "未确认"))
            if q:
                reject(question="")
                reject(steps=actions[1:])
            if index:
                altered = "CV" if index == 1 else "NPU"
                if targets[0] != B:
                    altered = "MiniCPM 5" if index == 1 else "本机助手"
                field = "selected" if targets[0] == B else "mode"
                old = json.dumps(pages[0], ensure_ascii=False)
                new = json.dumps(dict(pages[0], **{field: [altered] if field == "selected" else altered}),
                                 ensure_ascii=False)
                reject(trace=trace.replace(old, new), output=altered+"、"+answer[1])
    print("PASS apps66", len(CASES), "cases", len(TITLES), "apps", positive, "positive",
          negative, "negative", SUITE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test", action="store_true")
    group.add_argument("--paid", action="store_true")
    parser.add_argument("--batch", choices=("old", "new"))
    parser.add_argument("--count", type=int, default=len(CASES))
    parser.add_argument("--max-posts", type=int, default=LIMIT)
    args = parser.parse_args()
    verify()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and 1 <= args.count <= len(CASES) and 1 <= args.max_posts <= LIMIT, "parameters")
    check(__debug__ and sys.flags.isolated and sys.platform == "linux" and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent / "apps66"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = "apps66-"+args.batch
    d.CASES, d.APPS, d.SCREENS, d.evaluate = CASES, TITLES, SCREENS, evaluate
    sys.path.insert(0, str(HERE))
    import device_acceptance
    import session
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(set(TITLES) <= {x["id"] for x in device_acceptance.list_apps()} and
              session.verified_port(S) and all(device_acceptance.verified(k) for k in TITLES if k != S), "packages")
        print(json.dumps(dict(batch=args.batch, suite=SUITE, driver=DRIVER, cases=len(CASES),
                              apps=len(TITLES), cap=args.max_posts)), flush=True)
        return d.batch_run(Board(device_acceptance), args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
