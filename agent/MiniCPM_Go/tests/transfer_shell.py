"""Independent, paired, read-only application transfer trials.

python3 -IBu tests/transfer_shell.py --self-test
python3 -IBu tests/transfer_shell.py --paid --batch A
python3 -IBu tests/transfer_shell.py --paid --batch B

The frozen apps66 grader checks every real receipt, durable action, observed
window and final answer. No fixture or expected result is sent to the agent.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "app_trials.py"
PIN = "7d124524ff2520b91f97c3c8e7e7b36379563e3b004bbdbf891f49fe8626a223"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != PIN:
    raise RuntimeError("unexpected grader")
spec = importlib.util.spec_from_file_location("_transfer66_grader", SOURCE)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
d, Trial, check = g.d, g.Trial, g.check
PREFIX = "transfer66-"
READ = "各进一次，只看首页，不点任何控件，结束后回到对话。"

CASES = (
    Trial("帮我核对两个入口，本地聊天和系统设置。先打开后者，再去前者。"
          "它们窗口顶上分别写的什么？按到达顺序只抄两个标题，用顿号隔开。" + READ,
          (g.S, g.CHAT)),
    Trial("我想看看这两款应用各自用的是哪种模式。去视觉问答之前，请先打开图像生成，"
          "两边都要实际进去看。按先后只报右上角的两个模式名，中间加个顿号。" + READ,
          (g.ART, g.VQA), "modes"),
    Trial("应用商店跟 MaixHub 我都想看。先问我从哪边开始，等我回话再逐个打开。"
          "回来时按访问顺序写下两个首页的标题，用顿号隔开，省掉解释。" + READ,
          (g.HUB, g.STORE), question=r"先|哪|顺序|第一|开始",
          reply="从后一个开始，然后才轮到前一个。"),
    Trial("打开语音识别，帮我瞧瞧右上角现在的模式。如果是数字就接着进入本地视觉大模型，"
          "否则去应用商店。第二站只去符合条件的那家。只写第一站的模式名和第二站的"
          "首页标题原文，用顿号分开。" + READ, (g.ASR, g.VLM, g.STORE), "branch", "数字"),
    Trial("麻烦进一下跑分，看当前选中哪一项。如果选中 CPU 就打开灵感画室，"
          "否则打开语音合成。只走一条分支。回我两个词就行，前面是实际选中项，"
          "后面是第二个窗口的标题，中间用顿号。" + READ,
          (g.B, g.ART, g.TTS), "branch", "CPU"),
    Trial("把文档识别排在实时对话后面，按这个次序打开两个应用。"
          "它俩右上角各显示哪种模式？照进去的先后只写模式名，用顿号分开。" + READ,
          (g.OMNI, g.OCR), "modes"),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    g.verify()
    check(LIMIT == 60 and len(CASES) == len({c.prompt for c in CASES}) == 6, "suite-size")
    check({c.prompt for c in CASES}.isdisjoint(c.prompt for c in g.CASES), "prompt-collision")
    check({c.report for c in CASES} == {"titles", "modes", "branch"}, "coverage")
    check({app for c in CASES for app in c.route} == set(g.TITLES), "catalog")
    for c in CASES:
        check(c.prompt.endswith(READ) and bool(c.question) == bool(c.reply) and
              len(set(c.route)) == len(c.route) == 2 + bool(c.test) and
              (c.report != "modes" or set(c.route) <= g.MODES.keys()) and
              bool(c.test) == (c.report == "branch"), "scope")
        if c.test:
            options = g.TABS if c.route[0] == g.B else g.MODES[c.route[0]]
            check(c.test in options and c.test in c.prompt, "bad-predicate")
        check(not any(term in c.prompt + c.reply for term in (
            "镜头", "相机", "相册", "录音", "麦克风", "拍摄", "快门", "截图", "控制设备",
            "文件", "扫码", "上传", "下载", "安装", "亮度", "终端", "脚本", "工作区", "联网",
            "串流", "保存", "点击", "切换", "设置为", "按下", "修改",
        )), "unsafe-case")
    def keys(batch, count):
        return {d.request_key(batch, n, reply) for n in range(1, count+1) for reply in (False, True)}
    fresh = keys(PREFIX+"A", 6) | keys(PREFIX+"B", 6)
    check(len(fresh) == 24 and fresh.isdisjoint(keys("apps66-old", 8) | keys("apps66-new", 8)),
          "request-collision")


def self_test():
    # Independent offline samples for all initial pages, and every possible
    # selector value on both conditional tasks. No board libraries are loaded.
    initial = {k: options[0] for k, options in g.MODES.items()}
    initial[g.B] = "CV"
    visits, positives, negatives = [], 0, 0

    def receipt(app, value):
        labels = list(g.TABS) if app == g.B else [g.CONTROLS.get(app, "选择模式")]
        obs = dict(app=app, title=g.TITLES[app], rev=1, buttons=labels,
                   controls=[[label, 20+i*65, 44, int(label != value)] for i, label in enumerate(labels)])
        if app == g.B:
            obs["selected"] = [value]
        elif app in g.MODES:
            obs["mode"] = value
        elif app == g.HUB:
            obs["position"] = "1 / 2"
        return "open_app → " + g.TITLES[app] + " " + json.dumps(obs, ensure_ascii=False)

    for c in CASES:
        first = c.route[0]
        values = (initial.get(first),)
        if c.test:
            values = g.TABS if first == g.B else g.MODES[first]
        for value in values:
            second = c.route[2] if c.test and value != c.test else c.route[1]
            path = (first, second)
            if value == initial.get(first):
                visits.extend(path)
            observed = [value, initial.get(second)]
            lines = [receipt(k, v) for k, v in zip(path, observed)]
            actions = ([("go_ask", "review")] if c.question else []) + [("open_app", "done")]*2
            names = [g.TITLES[k] for k in path]
            if c.report == "modes":
                names = observed
            elif c.test:
                names[0] = value
            sample = dict(case=c, output="、".join(names), trace="\n".join(lines), steps=actions,
                          foreground=path, question="从哪一个开始？" if c.question else "")
            g.evaluate(**sample)
            positives += 1

            def reject(**change):
                nonlocal negatives
                try:
                    g.evaluate(**(sample | change))
                except d.Invalid:
                    negatives += 1
                    return
                raise RuntimeError("false positive")

            reject(output="收到")
            reject(output="、".join(names[::-1]))
            reject(steps=actions+[("tap_control", "done")])
            reject(steps=actions[:-1])
            reject(foreground=path[::-1])
            reject(trace=lines[0], foreground=path[:1], steps=actions[:-1])
            reject(trace="\n".join(lines[::-1]), foreground=path[::-1], output="、".join(names[::-1]))
            reject(trace=sample["trace"].replace('"rev": 1', '"rev": 0', 1))
            reject(trace=sample["trace"].replace('"controls":', '"removed":', 1))
            if c.question:
                reject(question="")
                reject(steps=actions[1:])
            if c.test:
                other = next(k for k in c.route[1:] if k != second)
                reject(trace=lines[0]+"\n"+receipt(other, initial.get(other)), foreground=(first, other),
                       output=value+"、"+g.TITLES[other])
                reject(output=sample["output"]+"、"+g.TITLES[other])
    check(len(visits) == len(set(visits)) == len(g.TITLES) == 12, "initial-coverage")
    print("PASS transfer66", len(CASES), "cases", len(visits), "apps",
          positives, "positive", negatives, "negative", SUITE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    parser.add_argument("--batch", choices=("A", "B"))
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
    folder = HERE.parent / "transfer66"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES, d.APPS, d.SCREENS, d.evaluate = CASES, g.TITLES, g.SCREENS, g.evaluate
    sys.path.insert(0, str(HERE))
    import device_acceptance
    import session
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(set(g.TITLES) <= {x["id"] for x in device_acceptance.list_apps()} and
              session.verified_port(g.S) and all(device_acceptance.verified(k) for k in g.TITLES if k != g.S),
              "packages")
        print(json.dumps(dict(batch=args.batch, suite=SUITE, grader=PIN, driver=g.DRIVER,
                              cases=len(CASES), apps=len(g.TITLES), cap=args.max_posts)), flush=True)
        return d.batch_run(g.Board(device_acceptance), args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
