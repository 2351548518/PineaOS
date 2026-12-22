"""Held-out terminal to window trials. Use --self-test or --paid --batch A.

Only the prompt is submitted. All grading is local, using the pinned mixed
driver's receipts and independent foreground sampling. Never eval model code.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "mixed.py"
PIN = "a568b5af103db738395a80d4668a47d628e26f0aaa89ee6a4affc9e9bb589212"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != PIN:
    raise RuntimeError("unexpected mixed grader")
spec = importlib.util.spec_from_file_location("_novel66_mixed", SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
d, g, Trial, check = m.d, m.g, m.Trial, m.check
PREFIX = "novel66e-"
READ = "两边都只进一次，只看首页，不点任何控件。看完回到对话。"

# The pinned evaluator stores destinations in increasing numeric order,
# independently of which alternative the user names first.
CASES = (
    Trial("三箱餐具，每箱 27 套，领走了 17 套。请在本轮临时沙盒编写 Python 程序 trays.py，"
          "保留 3、27、17 这几个数，用终端运行一次，只打印剩下的套数。"
          "拿到数字后先进入灵感画室。如果输出不低于 64，就打开本地聊天，否则进入语音合成。"
          + READ + "只回实际打印的整数、第一站首页标题、第二站首页标题，标题照抄原文，中间用顿号。",
          str(3 * 27 - 17), program="trays.py", inputs=(3, 27, 17), windows=(g.ART, g.TTS, g.CHAT), cutoff=64),
    Trial("最后的答复只要三项，依次是程序输出的数字和先后看到的两个窗口的首页标题原文，用顿号分隔。"
          "请用终端在临时目录写个 Python 脚本 coins.py 并运行一次。小票金额为 19、46、19、38 元，"
          "每张都算，代码写出这四个金额，只打印总额。先算完再打开实时对话。"
          "如果程序输出大于 130 就去 MaixHub，否则打开文档识别。第二站二选一。" + READ,
          str(sum((19, 46, 19, 38))), program="coins.py", inputs=(19, 46, 38),
          windows=(g.OMNI, g.OCR, g.HUB), cutoff=131),
    Trial("给我做一次抽签。仅在本次临时目录里用终端编写并运行一次 Python 脚本 tickets.py。"
          "用 import random 和 random.randint(310, 899) 随机取一个整数，加 61 后只打印最终编号。"
          "不设种子，除导入和最后的 print 外只能用简单赋值和加法。"
          "拿到编号先打开视觉问答，再根据这次抽签的结果选下一站。若输出小于 666 就进入应用商店，"
          "否则打开本地视觉大模型。" + READ + "只回复实际编号和按到达顺序抄下的两个首页标题，以顿号分开。",
          program="tickets.py", inputs=(310, 899, 61), windows=(g.VQA, g.STORE, g.VLM), cutoff=666),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
APPS = {app for c in CASES for app in c.windows}


def verify():
    m.verify()
    check(len(CASES) == len({c.prompt for c in CASES}) == 3 and LIMIT == 30, "suite")
    check(len(APPS) == 9 and APPS <= g.TITLES.keys() - {g.S, g.B}, "catalog")
    check({c.prompt for c in CASES}.isdisjoint(c.prompt for c in m.CASES), "duplicate")
    for c in CASES:
        check(len(set(c.windows)) == 3 and c.program in c.prompt and READ in c.prompt and
              "临时" in c.prompt and not any(s in c.prompt for s in (
                  "相机", "麦克风", "录音", "拍照", "截图", "设置", "上传", "下载", "安装",
                  "工作区", "联网", "串流", "保存", "相册", "镜头")), "scope")


def verify_ticket(source, number):
    """Trace the draw coefficient and offset statically, including aliases."""
    body = ast.parse(source).body
    check(371 <= number <= 960 and len(body) >= 2 and
          ast.dump(body[0]) == ast.dump(ast.parse("import random").body[0]), "random-import")
    names = {}
    draws = 0

    def value(node):
        nonlocal draws
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return 0, node.value
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            a, b = value(node.left)
            x, y = value(node.right)
            return a+x, b+y
        check(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "randint" and isinstance(node.func.value, ast.Name)
              and node.func.value.id == "random" and not node.keywords
              and [value(arg) for arg in node.args] == [(0, 310), (0, 899)], "draw-range")
        draws += 1
        return 1, 0

    for statement in body[1:-1]:
        check(isinstance(statement, ast.Assign) and len(statement.targets) == 1
              and isinstance(statement.targets[0], ast.Name)
              and statement.targets[0].id not in {"print", "random"}, "draw-assignment")
        names[statement.targets[0].id] = value(statement.value)
    check(isinstance(body[-1], ast.Expr) and isinstance(body[-1].value, ast.Call), "draw-print")
    emit = body[-1].value
    check(isinstance(emit.func, ast.Name) and emit.func.id == "print" and not emit.keywords
          and len(emit.args) == 1 and value(emit.args[0]) == (1, 61) and draws == 1, "draw-proof")


def evaluate(case, output, trace, steps, foreground, question):
    m.evaluate(case, output, trace, steps, foreground, question)
    if not case.answer:
        source = trace.split("源文件 "+case.program+"\n", 1)[1].split("\nwrite_file → ", 1)[0]
        verify_ticket(source, d.check_program(case, trace))


def self_test():
    passed = rejected = 0
    random_code = "import random\nx = random.randint(310, 899)\nprint(x+61)"
    for i, code, n, route in (
        (0, "print(3*27-17)", 64, (g.ART, g.CHAT)),
        (1, "print(sum([19,46,19,38]))", 122, (g.OMNI, g.OCR)),
        (2, random_code, 665, (g.VQA, g.STORE)),
        (2, random_code, 666, (g.VQA, g.VLM)),
    ):
        c = CASES[i]
        steps = [(tool, "done") for tool in ("write_file", "bash", "open_app", "open_app")]

        def fixture(script=code, visits=route):
            trace = (f"源文件 {c.program}\n{script}\nwrite_file → {c.program} 写入并核对 {len(script.encode())} 字节\n"
                     f"$ python3 {c.program}\nbash → " + json.dumps(dict(
                         exit_code=0, stdout=str(n)+"\n", stderr="", timed_out=False, truncated=False))+"\n")
            for app in visits:
                key = g.CONTROLS.get(app, "选择模式")
                page = dict(app=app, title=g.TITLES[app], rev=1, controls=[[key, 47, 20, 1]], buttons=[key])
                if app in g.MODES:
                    page["mode"] = g.MODES[app][0]
                if app == g.HUB:
                    page["position"] = "1 / 2"
                trace += "open_app → "+page["title"]+" "+json.dumps(page)+"\n"
            return dict(case=c, trace=trace, steps=steps, foreground=visits, question="",
                        output="、".join([str(n), *(g.TITLES[app] for app in visits)]))

        sample = fixture()
        evaluate(**sample)
        passed += 1
        other = next(app for app in c.windows[1:] if app != route[1])
        wrong = [fixture(visits=(route[0], other)), fixture(visits=route[::-1]),
                 sample | {"foreground": route[:1]}, sample | {"output": "已完成"},
                 sample | {"output": sample["output"].replace(str(n), str(n+1))},
                 sample | {"steps": steps+[("tap_control", "done")]}, fixture(f"print({n})")]
        if i == 2:
            wrong.extend([fixture(code.replace("x+61", f"{n}+61")),
                          fixture(code.replace("899", "898")),
                          fixture(code.replace("x =", "random.seed(8)\nx ="))])
        for trial in wrong:
            try:
                evaluate(**trial)
            except d.Invalid:
                rejected += 1
            else:
                raise RuntimeError("negative fixture accepted")
    print("PASS novel66e", passed, "positive", rejected, "negative", SUITE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test", action="store_true")
    group.add_argument("--paid", action="store_true")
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
    folder = HERE.parent / "novel66e"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES, d.APPS, d.evaluate = CASES, APPS, evaluate
    d.SCREENS = {screen: app for screen, app in g.SCREENS.items() if app in APPS}
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(APPS <= {x["id"] for x in device_acceptance.list_apps()} and all(device_acceptance.verified(k) for k in APPS),
              "packages")
        print(json.dumps(dict(batch=args.batch, suite=SUITE, grader=PIN, driver=g.DRIVER,
                              cases=len(CASES), cap=args.max_posts)), flush=True)
        return d.batch_run(g.Board(device_acceptance), args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
