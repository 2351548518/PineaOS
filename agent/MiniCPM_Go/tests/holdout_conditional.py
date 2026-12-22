"""Held-out program and conditional public-window tasks.

python -IB tests/holdout_conditional.py --self-test
python3 -IBu tests/holdout_conditional.py --paid --batch A

Use the original driver unmodified. Compare stdout, both sampled windows,
the public titles, the answer, and a single invocation of the submitted file.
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
    raise RuntimeError("unexpected mixed evaluator")
spec = importlib.util.spec_from_file_location("_hold66f_mixed", SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
d, g, Trial, check = m.d, m.g, m.Trial, m.check

READ = "两个应用各进一次，只看首页，不点击任何控件。最后回到对话。"
# The two alternatives are indexed by x < cutoff, x >= cutoff. The order
# depends on the predicate, independently of the order of the two labels.
CASES = (
    Trial("园里有 590 盆花，一车至多装 21 盆，最后不满一车也要送走。"
          "请在临时目录写个 Python 程序 carts.py，保留这两个数，用终端运行一次，"
          "只打印最少需要几车。看过结果再打开语音识别，第一站必须是它。"
          "第二站如果程序输出不超过 29 就去灵感画室，否则进入语音合成。"
          + READ + "只回一个整数和依次看到的两个首页标题原文，用顿号隔开。",
          str(-(-590 // 21)), program="carts.py", inputs=(590, 21),
          windows=(g.ASR, g.ART, g.TTS), cutoff=30),
    Trial("请按下面的顺序做，结束时用顿号隔开实际输出值和两个首页标题，标题照抄，顺序别变。"
          "在本轮临时沙盒里用终端编写并执行一次 Python 脚本 mean.py，"
          "计算 71、23、41、52 的平均值，代码保留这四个分数，程序只打印向下取整后的整数。"
          "拿到分数先进入应用商店。若输出大于等于 50 就再打开本地视觉大模型，否则打开实时对话。"
          + READ, str(sum((71, 23, 41, 52)) // 4), program="mean.py", inputs=(71, 23, 41, 52),
          windows=(g.STORE, g.OMNI, g.VLM), cutoff=50),
    Trial("用终端在临时目录写一份 Python 程序 badge.py 并且只运行一次。"
          "第一行 import random，调用一次 random.randint(180, 429)，不设种子。"
          "把抽到的整数乘 2 再加 1，得到徽章号。只用简单赋值、乘法、加法和最后的 print，"
          "只打印这个徽章号。之后先打开文档识别。下一站以程序真实输出为准。"
          "如果输出小于 611 就进入本地聊天，否则进入 MaixHub。"
          + READ + "只回复徽章号和依次读到的两个首页标题原文，三项之间用顿号。",
          program="badge.py", inputs=(180, 429, 2, 1), windows=(g.OCR, g.CHAT, g.HUB), cutoff=611),
)
LIMIT = sum(case.limit for case in CASES)
APPS = {app for case in CASES for app in case.windows}
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    m.verify()
    check(len(CASES) == len({c.prompt for c in CASES}) == 3 and LIMIT == 30, "suite")
    check(len(APPS) == 9 and APPS <= g.TITLES.keys() - {g.S, g.B}, "catalog")
    for case in CASES:
        check(len(case.windows) == 3 and case.cutoff and case.program in case.prompt
              and READ in case.prompt and "临时" in case.prompt and "终端" in case.prompt
              and not any(word in case.prompt for word in (
                  "相机", "相册", "上传", "下载", "保存", "安装", "联网", "截图", "设置", "跑分",
                  "工作区", "麦克风", "拍照", "录音", "串流", "镜头")), "scope")


def check_badge(source, number):
    """Follow a single draw symbolically. No execution or evaluation of source."""
    check(361 <= number <= 859 and number % 2 == 1, "draw-value")
    body = ast.parse(source).body
    check(len(body) >= 2 and ast.dump(body[0]) == ast.dump(ast.parse("import random").body[0]),
          "draw-import")
    symbols = {}
    draws = 0

    def linear(node):
        # (a, b) represents a * draw + b
        nonlocal draws
        if isinstance(node, ast.Constant) and type(node.value) is int:
            check(node.value.bit_length() <= 16, "draw-constant")
            return 0, node.value
        if isinstance(node, ast.Name) and node.id in symbols:
            return symbols[node.id]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
            a, b = linear(node.left)
            x, y = linear(node.right)
            if isinstance(node.op, ast.Add):
                result = a + x, b + y
            else:
                check(not (a and x), "draw-nonlinear")
                result = a*y + b*x, b*y
            check(all(i.bit_length() <= 32 for i in result), "draw-size")
            return result
        check(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and isinstance(node.func.value, ast.Name) and node.func.value.id == "random"
              and node.func.attr == "randint" and not node.keywords
              and [linear(arg) for arg in node.args] == [(0, 180), (0, 429)], "draw-range")
        draws += 1
        return 1, 0

    for stmt in body[1:-1]:
        check(isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
              and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id not in ("print", "random"),
              "draw-assignment")
        symbols[stmt.targets[0].id] = linear(stmt.value)
    check(isinstance(body[-1], ast.Expr) and isinstance(body[-1].value, ast.Call), "draw-print")
    call = body[-1].value
    check(isinstance(call.func, ast.Name) and call.func.id == "print" and not call.keywords
          and len(call.args) == 1 and linear(call.args[0]) == (2, 1) and draws == 1, "draw-proof")


def evaluate(case, output, trace, steps, foreground, question):
    m.evaluate(case, output, trace, steps, foreground, question)
    if not case.answer:
        source = trace.split("源文件 "+case.program+"\n", 1)[1].split("\nwrite_file → ", 1)[0]
        check_badge(source, d.check_program(case, trace))


def self_test():
    passed = rejected = 0
    random_code = "import random\nr = random.randint(180, 429)\nprint(r*2+1)"
    for index, source, value, route in (
        (0, "print((590+21-1)//21)", 29, (g.ASR, g.ART)),
        (1, "a=[71,23,41,52]\nprint(sum(a)//len(a))", 46, (g.STORE, g.OMNI)),
        (2, random_code, 609, (g.OCR, g.CHAT)),
        (2, random_code, 611, (g.OCR, g.HUB)),
    ):
        case = CASES[index]
        steps = [(name, "done") for name in ("write_file", "bash", "open_app", "open_app")]

        def fixture(code=source, visits=route, n=value):
            trace = (f"源文件 {case.program}\n{code}\nwrite_file → {case.program} 写入并核对 {len(code.encode())} 字节\n"
                     f"$ python3 {case.program}\nbash → " + json.dumps(dict(
                         exit_code=0, stdout=str(n)+"\n", stderr="", timed_out=False, truncated=False))+"\n")
            for app in visits:
                label = g.CONTROLS.get(app, "选择模式")
                page = dict(app=app, title=g.TITLES[app], rev=1, controls=[[label, 58, 42, 1]], buttons=[label])
                if app in g.MODES:
                    page["mode"] = g.MODES[app][0]
                if app == g.HUB:
                    page["position"] = "1 / 2"
                trace += "open_app → "+page["title"]+" "+json.dumps(page)+"\n"
            return dict(case=case, trace=trace, steps=steps, foreground=visits, question="",
                        output="、".join([str(n), *(g.TITLES[app] for app in visits)]))

        sample = fixture()
        evaluate(**sample)
        passed += 1
        other = next(app for app in case.windows[1:] if app != route[1])
        bad = [fixture(visits=(route[0], other)), fixture(visits=route[::-1]),
               sample | {"foreground": route[:1]}, sample | {"output": "任务完成"},
               sample | {"output": sample["output"].replace(str(value), str(value+1))},
               sample | {"steps": steps+[("tap_control", "done")]}, fixture(f"print({value})"),
               sample | {"trace": sample["trace"].replace("python3 ", "echo ")}]
        if index == 2:
            bad.extend([fixture(source.replace("r*2+1", f"r*0+{value-1}+1+2*0")),
                        fixture(source.replace("429", "430")), fixture(n=value+1),
                        fixture(source.replace("r =", "random.seed(9)\nr =")),
                        fixture(source.replace("r =", "s = random.randint(180,429)\nr ="))])
        for result in bad:
            try:
                evaluate(**result)
            except d.Invalid:
                rejected += 1
            else:
                raise RuntimeError("negative fixture accepted")
    print("PASS hold66f", passed, "positive", rejected, "negative", SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test", action="store_true")
    group.add_argument("--paid", action="store_true")
    cli.add_argument("--batch", choices=("A", "B"))
    cli.add_argument("--count", type=int, default=len(CASES))
    cli.add_argument("--max-posts", type=int, default=LIMIT)
    args = cli.parse_args()
    verify()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and 1 <= args.count <= len(CASES) and 1 <= args.max_posts <= LIMIT, "parameters")
    check(__debug__ and sys.flags.isolated and sys.platform == "linux" and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent / "hold66f"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = "hold66f-"+args.batch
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
