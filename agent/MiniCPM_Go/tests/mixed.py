"""Three independent programming and public-window tasks on the paired board.

python3 -IBu tests/mixed.py --self-test
python3 -IBu tests/mixed.py --paid --batch A

The offline grader never executes model code. Live submissions use the frozen
driver with its original activity guards, session restore and persistent cap.
"""
import argparse
import ast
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
GRADER = "7d124524ff2520b91f97c3c8e7e7b36379563e3b004bbdbf891f49fe8626a223"
SOURCE = HERE / "app_trials.py"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != GRADER:
    raise RuntimeError("unexpected grader")
spec = importlib.util.spec_from_file_location("_mixed66_windows", SOURCE)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
d, check = g.d, g.check
PREFIX = "mixed66-"
TMP = "只用本次临时沙盒。自行编写完整的 Python 程序，程序只打印计算出的一个整数。"
READ = ("每个目标只进一次，只看首页，不点击任何控件，不拍摄。看完回到对话。"
        "最终只回复程序实际输出的整数和按访问顺序排列的两个首页标题原文，三项用顿号隔开。")


@dataclass(frozen=True)
class Trial(d.Case):
    inputs: tuple = ()
    cutoff: int = 0


CASES = (
    Trial(TMP+"请用终端写 books.py 并执行一次，计算买 27 本书、每本 16 元、整单减 35 元后的应付金额。"
          "程序里保留三个原始整数。拿到输出后，先打开语音合成，再去应用商店。"+READ,
          str(27*16-35), program="books.py", windows=(g.TTS, g.STORE), inputs=(27, 16, 35)),
    Trial(TMP+"在终端编写并运行一次 bolts.py。把 873 个螺栓每 14 个装成一袋，"
          "用这两个原始整数求装完全部整袋后还剩多少个。读到输出后先进入 MaixHub。"
          "如果程序输出小于 7 就接着打开视觉问答，否则打开文档识别。第二站只走命中的分支。"+READ,
          str(873 % 14), program="bolts.py", windows=(g.HUB, g.VQA, g.OCR), inputs=(873, 14), cutoff=7),
    Trial(TMP+"请在终端编写 drawscore.py 并执行一次。用 random.randint 从 200 到 799（含两端）"
          "随机抽一次，不设种子。给抽得的数加 37 分，只打印加分后的总分。代码只用导入、顺序赋值、"
          "加法和最后的 print。得到总分后先打开本地聊天。如果总分小于 537 就再打开灵感画室，"
          "否则再进入语音识别。只走符合实际总分的分支。"+READ,
          program="drawscore.py", branch="draw", windows=(g.CHAT, g.ART, g.ASR), cutoff=537),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
APPS = {app for c in CASES for app in c.windows}


def check_draw(tree, number):
    """Follow the one draw through assignments and addition to the printed score.

    Pairs denote (coefficient of draw, integer offset). Only inspect AST nodes.
    A dummy draw followed by a constant print cannot establish the branch.
    """
    check(237 <= number <= 836, "score-range")
    slots, modules, draws = {}, set(), set()
    calls = 0

    def value(node):
        nonlocal calls
        if isinstance(node, ast.Name) and node.id in slots:
            return slots[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return (0, node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            a, b = value(node.left)
            x, y = value(node.right)
            return a+x, b+y
        check(isinstance(node, ast.Call) and not node.keywords and len(node.args) == 2, "draw-expression")
        fn = node.func
        check((isinstance(fn, ast.Name) and fn.id in draws) or
              (isinstance(fn, ast.Attribute) and fn.attr == "randint" and isinstance(fn.value, ast.Name)
               and fn.value.id in modules), "draw-function")
        check([value(x) for x in node.args] == [(0, 200), (0, 799)], "draw-range")
        calls += 1
        return (1, 0)

    for statement in tree.body[:-1]:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            check(len(statement.names) == 1, "draw-import")
            name = statement.names[0]
            alias = name.asname or name.name
            check(alias not in slots and alias != "print", "shadow")
            if isinstance(statement, ast.Import):
                check(name.name == "random", "draw-import")
                modules.add(alias)
            else:
                check(statement.module == "random" and not statement.level and name.name == "randint", "draw-import")
                draws.add(alias)
        else:
            check(isinstance(statement, ast.Assign) and len(statement.targets) == 1 and
                  isinstance(statement.targets[0], ast.Name), "draw-statement")
            key = statement.targets[0].id
            check(key not in modules | draws | {"print"}, "shadow")
            slots[key] = value(statement.value)
    last = tree.body[-1]
    check(isinstance(last, ast.Expr) and isinstance(last.value, ast.Call), "score-print")
    emit = last.value
    check(isinstance(emit.func, ast.Name) and emit.func.id == "print" and len(emit.args) == 1 and
          not emit.keywords and value(emit.args[0]) == (1, 37) and calls == 1, "score-provenance")


def evaluate(case, output, trace, steps, foreground, question):
    check(not question and "工作区 " not in trace, "scope")
    check(steps[:2] == [("write_file", "done"), ("bash", "done")] and
          all(name in g.TOOLS for name, _ in steps[2:]), "program-order")
    events = list(re.finditer(r"(?m)^([a-z_]+) → ([^\n]*)$", trace))
    check([m[1] for m in events] == [name for name, _ in steps], "receipt-order")
    # The original program checker ties the byte count, script path and sole
    # interpreter invocation to a clean, complete integer stdout receipt.
    number = d.check_program(case, trace)
    start = "源文件 "+case.program+"\n"
    check(trace.count(start) == 1 and trace.index(start) < events[0].start() and
          trace.count("\n$ ") == 1 and events[0].end() <= trace.index("\n$ ") < events[1].start(),
          "source-order")
    code = trace[trace.index(start)+len(start):events[0].start()-1]
    tree = ast.parse(code)
    if case.branch:
        check_draw(tree, number)
    else:
        literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and type(n.value) is int}
        check(set(case.inputs) <= literals, "missing-operands")
    route = case.windows
    if case.cutoff:
        route = (route[0], route[1 if number < case.cutoff else 2])
    reply = unicodedata.normalize("NFKC", output)
    match = re.fullmatch(r"[\s*\x60]*([0-9]+)[\s*\x60,、]+(.+)", reply, re.S)
    check(match and match[1] == str(number), "answer-stdout")
    # Preserve the original independently sampled foreground sequence. Never
    # infer it from the expected route or from the agent's textual response.
    g.evaluate(g.Trial(case.prompt, route), match[2], trace[events[1].end():],
               steps[2:], foreground, question)


def verify():
    g.verify()
    check(len(CASES) == len({c.prompt for c in CASES}) == 3 and LIMIT == 30, "suite")
    check(len(APPS) == 8 and APPS <= (g.TITLES.keys() - {g.S, g.B}), "catalog")
    for c in CASES:
        check(c.prompt.startswith(TMP) and c.prompt.endswith(READ) and c.program in c.prompt and
              re.fullmatch("[a-z]+[.]py", c.program) and len(c.windows) == 2+bool(c.cutoff)
              and not any(t in c.prompt for t in ("相机", "相册", "麦克风", "截图", "联网", "上传",
                  "保存", "工作区", "安装", "跑分", "设置", "串流", "下载", "录音")), "scope")


def self_test():
    # These are synthetic receipts only. No generated or fixture code runs.
    examples = (
        (0, "print(27 * 16 - 35)", 397, (g.TTS, g.STORE)),
        (1, "n = 873\nprint(n % 14)", 5, (g.HUB, g.VQA)),
        (2, "import random\nx=random.randint(200,799)\nprint(x+37)", 536, (g.CHAT, g.ART)),
        (2, "from random import randint\nprint(37 + randint(200,799))", 537, (g.CHAT, g.ASR)),
    )
    negatives = 0
    for idx, code, n, route in examples:
        c = CASES[idx]
        def source(body):
            return f"源文件 {c.program}\n{body}\nwrite_file → {c.program} 写入并核对 {len(body.encode())} 字节\n"
        command = "$ python3 "+c.program+"\nbash → "+json.dumps(
            dict(exit_code=0, stderr="", stdout=str(n)+"\n", timed_out=False, truncated=False))+"\n"
        def page(app):
            label = g.CONTROLS.get(app, "选择模式")
            receipt = dict(app=app, title=g.TITLES[app], buttons=[label], rev=1, controls=[[label, 32, 44, 1]])
            if app == g.HUB:
                receipt["position"] = "1 / 2"
            if app in g.MODES:
                receipt["mode"] = g.MODES[app][0]
            return "open_app → "+g.TITLES[app]+" "+json.dumps(receipt)+"\n"
        pages = "".join(map(page, route))
        steps = [(t, "done") for t in ("write_file", "bash", "open_app", "open_app")]
        reply = "、".join([str(n), *(g.TITLES[app] for app in route)])
        sample = dict(case=c, trace=source(code)+command+pages, output=reply,
                      steps=steps, foreground=route, question="")
        evaluate(**sample)
        def reject(**change):
            nonlocal negatives
            try:
                evaluate(**(sample | change))
            except d.Invalid:
                negatives += 1
                return
            raise RuntimeError("negative fixture accepted")
        reject(output=reply.replace(str(n), str(n+1)))
        reject(output=str(n)+"、已完成")
        reject(steps=steps+[("tap_control", "done")])
        reject(steps=steps[1:])
        reject(trace=pages+source(code)+command)
        reject(trace=source(code)+command.replace("python3", "echo")+pages)
        reject(trace=source(code)+command.replace('"exit_code": 0', '"exit_code": 1')+pages)
        reject(trace=source(code)+command.replace('"truncated": false', '"truncated": true')+pages)
        reject(trace=source("print("+str(n)+")")+command+pages)
        reject(trace=sample["trace"].replace('"rev": 1', '"rev": 0', 1))
        reject(foreground=route[::-1])
        reject(foreground=route[:1])
        reject(trace=sample["trace"]+"工作区 export")
        if c.cutoff:
            other = next(x for x in c.windows[1:] if x != route[1])
            reject(trace=source(code)+command+page(route[0])+page(other), foreground=(route[0], other),
                   output=reply.replace(g.TITLES[route[1]], g.TITLES[other]))
        if c.branch:
            reject(trace=source("import random\nx=random.randint(200,799)\nprint("+str(n)+")")+command+pages)
            reject(trace=source(code.replace("799", "720"))+command+pages)
            reject(trace=source(code.replace("37", "36"))+command+pages)
    print("PASS mixed66", len(examples), "positive", negatives, "negative", SUITE)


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
    folder = HERE.parent / "mixed66"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES, d.APPS, d.evaluate = CASES, APPS, evaluate
    d.SCREENS = {screen: k for screen, k in g.SCREENS.items() if k in APPS}
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(APPS <= {x["id"] for x in device_acceptance.list_apps()} and all(device_acceptance.verified(k) for k in APPS),
              "packages")
        print(json.dumps(dict(batch=args.batch, suite=SUITE, grader=GRADER, driver=g.DRIVER,
                              cases=len(CASES), cap=args.max_posts)), flush=True)
        return d.batch_run(g.Board(device_acceptance), args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
