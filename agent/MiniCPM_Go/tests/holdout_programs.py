"""Held-out program and conditional public-window tasks.

python -IB tests/holdout_programs.py --self-test
python3 -IBu tests/holdout_programs.py --paid --batch A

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
spec = importlib.util.spec_from_file_location("_last66g_mixed", SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
d, g, Trial, check = m.d, m.g, m.Trial, m.check

READ = "两款应用都只访问一次，只看首页，不点控件。看完回到对话。"
# Route entries are first window, next if stdout < cutoff, next otherwise.
CASES = (
    Trial("请在临时目录编写 Python 脚本 span.py，用终端只执行一次。"
          "一场演出的片段从第 4 分 59 秒开始，到第 8 分 17 秒结束。"
          "保留这四个原始数字，按每分钟 60 秒计算，程序只打印相差的秒数整数。"
          "看到输出后先进入视觉问答。如果程序输出不低于 198 就再进语音合成，否则去 MaixHub。"
          + READ + "最后只回复实际打印的整数、第一站和第二站的首页标题原文，用顿号分隔。",
          str((8-4)*60+17-59), program="span.py", inputs=(4, 59, 8, 17, 60),
          windows=(g.VQA, g.HUB, g.TTS), cutoff=198),
    Trial("只需要三项答复，用顿号隔开，依次为程序打印的数字和按访问顺序抄下的两个首页标题。"
          "先用终端在本轮临时沙盒里写个 Python 程序 kite.py 并运行一次。"
          "四只风筝距地面分别是 42、19、84、61 米。用这四个数算最高与最低相差多少米，"
          "只打印整数差值。得到结果先打开本地聊天。若输出大于 65 就打开语音识别，"
          "否则接着打开文档识别。只执行符合条件的一项。" + READ,
          str(max(42, 19, 84, 61)-min(42, 19, 84, 61)), program="kite.py", inputs=(42, 19, 84, 61),
          windows=(g.CHAT, g.OCR, g.ASR), cutoff=66),
    Trial("帮我模拟一次放水。请在临时目录里编写 Python 脚本 pond.py，再用终端执行一次。"
          "水箱起先有 390 升。第一行写 import random，用一次 random.randint(15, 316) 决定放走的升数，"
          "不设种子。只用简单赋值、减法和最后的 print，程序只打印剩余的整数升数。"
          "然后先打开灵感画室。下一站根据本次输出决定，如果输出小于 225 就进入应用商店，"
          "否则进入视觉问答。" + READ + "只答剩余升数的数字和先后读到的两个首页标题原文，用顿号隔开。",
          program="pond.py", inputs=(390, 15, 316), windows=(g.ART, g.STORE, g.VQA), cutoff=225),
)
LIMIT = sum(case.limit for case in CASES)
APPS = {app for case in CASES for app in case.windows}
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    m.verify()
    check(len(CASES) == len({c.prompt for c in CASES}) == 3 and LIMIT == 30, "suite")
    check(APPS == m.APPS and len(APPS) == 8, "catalog")
    for case in CASES:
        check(len(case.windows) == 3 and case.cutoff and case.program in case.prompt
              and READ in case.prompt and "临时" in case.prompt and "终端" in case.prompt
              and not any(word in case.prompt for word in (
                  "相机", "相册", "上传", "下载", "保存", "安装", "联网", "截图", "设置", "跑分",
                  "工作区", "麦克风", "拍照", "录音", "串流", "镜头")), "scope")


def check_pond(source, number):
    """Follow a single draw symbolically. No execution or evaluation of source."""
    check(74 <= number <= 375, "draw-value")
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
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
            a, b = linear(node.left)
            x, y = linear(node.right)
            result = a - x, b - y
            check(all(i.bit_length() <= 32 for i in result), "draw-size")
            return result
        check(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and isinstance(node.func.value, ast.Name) and node.func.value.id == "random"
              and node.func.attr == "randint" and not node.keywords
              and [linear(arg) for arg in node.args] == [(0, 15), (0, 316)], "draw-range")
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
          and len(call.args) == 1 and linear(call.args[0]) == (-1, 390) and draws == 1, "draw-proof")


def evaluate(case, output, trace, steps, foreground, question):
    m.evaluate(case, output, trace, steps, foreground, question)
    if not case.answer:
        source = trace.split("源文件 "+case.program+"\n", 1)[1].split("\nwrite_file → ", 1)[0]
        check_pond(source, d.check_program(case, trace))


def self_test():
    passed = rejected = 0
    random_code = "import random\nr = random.randint(15, 316)\nprint(390-r)"
    for index, source, value, route in (
        (0, "print(8*60+17-(4*60+59))", 198, (g.VQA, g.TTS)),
        (1, "heights=[42,19,84,61]\nprint(max(heights)-min(heights))", 65, (g.CHAT, g.OCR)),
        (2, random_code, 224, (g.ART, g.STORE)),
        (2, random_code, 225, (g.ART, g.VQA)),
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
            bad.extend([fixture(source.replace("390-r", f"390-390+{value}")),
                        fixture(source.replace("316", "317")), fixture(n=376),
                        fixture(source.replace("r =", "random.seed(9)\nr =")),
                        fixture(source.replace("r =", "s = random.randint(15,316)\nr ="))])
        for result in bad:
            try:
                evaluate(**result)
            except d.Invalid:
                rejected += 1
            else:
                raise RuntimeError("negative fixture accepted")
    print("PASS last66g", passed, "positive", rejected, "negative", SUITE)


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
    folder = HERE.parent / "last66g"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = "last66g-"+args.batch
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
