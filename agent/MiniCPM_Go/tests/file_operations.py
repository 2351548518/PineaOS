"""First-attempt tests for scratch file changes, handoffs and conditional visits.

python3 -IBu tests/file_operations.py --self-test
python3 -IBu tests/file_operations.py --paid --batch A [--count 4] [--max-posts 48]

Each batch has an independent ledger. Restarting a batch consumes only unused
slots. The grader never executes submitted code or logs prompts or traces.
"""

import argparse
import ast
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import operator
import os
from pathlib import Path
import re
import sys
import unicodedata


HERE = Path(__file__).resolve().parent
GRADER = "7d124524ff2520b91f97c3c8e7e7b36379563e3b004bbdbf891f49fe8626a223"
if hashlib.sha256((HERE / "app_trials.py").read_bytes()).hexdigest() != GRADER:
    raise RuntimeError("unexpected public-page grader")
spec = importlib.util.spec_from_file_location("_files67_pages", HERE / "app_trials.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
d, check = g.d, g.check


@dataclass(frozen=True)
class Trial:
    prompt: str
    program: str
    operands: tuple
    result: int = 0
    file: str = ""
    initial: int = 0
    revised: int = 0
    question: str = ""
    reply: str = ""
    route: tuple = ()  # first, second below cutoff, second at or above cutoff
    cutoff: int = 0
    report: str = "titles"
    draw: tuple = ()
    limit: int = 12


TMP = "只用本次临时沙盒。"
READ = "只走符合条件的路线，两款应用各进一次，只看首页，不点任何控件。看完回到对话。"
CASES = (
    Trial(
        TMP + "核一笔展会采购，23 套展架每套 41 元，17 个灯夹每个 13 元。"
        "编写 Python 脚本 bill.py，用这四个原数和加乘运算计算，只打印原价整数。"
        "用终端执行一次 python3 bill.py > due.txt，再单独执行 cat due.txt 读回原价。"
        "结算时整单减 89 元，请用 write_file 将实付金额的纯数字覆盖写入 due.txt，"
        "再单独执行 cat due.txt 核对。按两次读回顺序只回复原价和实付金额，用顿号分隔。",
        "bill.py",
        (23, 41, 17, 13),
        23 * 41 + 17 * 13,
        "due.txt",
        revised=23 * 41 + 17 * 13 - 89,
    ),
    Trial(
        "请先问我仓库的期初库存是多少件，等我回答再开始。"
        + TMP
        + "用 write_file 将我给的件数以纯数字写入 stock.txt，单独执行 cat stock.txt 读回。"
        "当天发出 7 箱，每箱 18 件，之后退回 29 件。请编写 Python 程序 tally.py，"
        "用 int(input()) 取期初数，按这三个原数做加减乘运算，只打印期末库存整数。"
        "用终端执行一次 python3 tally.py < stock.txt。用 write_file 将输出的纯数字覆盖写入"
        " stock.txt，再单独执行 cat stock.txt 读回。只回复期初和期末两项，用顿号分隔。",
        "tally.py",
        (7, 18, 29),
        412 - 7 * 18 + 29,
        "stock.txt",
        initial=412,
        revised=412 - 7 * 18 + 29,
        question=r"(?=.*(?:库存|期初|起始|原有))(?=.*(?:多少|几件|数量|请提供|请告诉))",
        reply="期初有 412 件。",
    ),
    Trial(
        TMP + "做一轮素材交接。先用 write_file 把每组素材数 26 以纯数字写入 unit.txt，"
        "单独执行 cat unit.txt 读回。共 7 组，另有 31 份散件，剔除 13 份重复件。"
        "编写 Python 程序 assets.py，用 int(input()) 读每组份数，用上述原数和加减乘运算"
        "算出净份数，只打印这个整数。用终端执行一次 python3 assets.py < unit.txt。"
        "拿到结果才打开本地聊天。如果输出小于 200 就进入灵感画室，否则进入语音合成。"
        + READ
        + "最后只回复实际输出的数和按访问顺序看到的两个首页右上角的当前模式名，用顿号分隔。",
        "assets.py",
        (7, 31, 13),
        26 * 7 + 31 - 13,
        "unit.txt",
        initial=26,
        route=(g.CHAT, g.ART, g.TTS),
        cutoff=200,
        report="modes",
    ),
    Trial(
        TMP + "模拟宣传册排期。每期 9 页，另有封面等固定 4 页。请用终端编写并运行一次"
        " Python 脚本 layout.py。首行 import random，只调用一次 random.randint(12, 31) "
        "模拟期数，不设种子。只用这些原数、简单赋值、乘法、加法和最后的 print，"
        "只打印总页数整数。看到结果后先进入灵感画室。若程序输出不低于 202 就再打开本地聊天，"
        "否则进入语音合成。"
        + READ
        + "只回复程序实际输出的整数和按访问顺序看到的两个首页标题原文，用顿号隔开。",
        "layout.py",
        (9, 4),
        route=(g.ART, g.TTS, g.CHAT),
        cutoff=202,
        draw=(12, 31),
    ),
)
APPS = {g.CHAT, g.ART, g.TTS}
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    g.verify()
    check(len(CASES) == len({c.prompt for c in CASES}) == 4 and LIMIT == 48, "suite")
    for c in CASES:
        check(
            c.program in c.prompt
            and TMP in c.prompt
            and "用终端" in c.prompt
            and (not c.file or "cat " + c.file in c.prompt)
            and bool(c.question) == bool(c.reply)
            and (not c.route or (READ in c.prompt and set(c.route) == APPS and len(c.route) == 3))
            and not any(
                x in c.prompt
                for x in (
                    "相机",
                    "摄像",
                    "上传",
                    "下载",
                    "录音",
                    "安装",
                    "设置",
                    "联网",
                    "工作区",
                    "保存",
                    "相册",
                    "麦克风",
                    "截图",
                )
            ),
            "scope",
        )


def check_source(c, code, actual):
    """Follow only the small arithmetic grammar in the briefs, never eval.

    Each value carries its contributing operands. A dead calculation plus a
    constant print, or a discarded input or random draw, cannot earn credit.
    For the simulation verify the formula for every possible draw.
    """
    try:
        body = ast.parse(code).body
    except (SyntaxError, ValueError, RecursionError):
        raise d.Invalid("source-syntax")
    if c.draw:
        check(
            body and ast.dump(body.pop(0)) == ast.dump(ast.parse("import random").body[0]),
            "draw-import",
        )
        samples = tuple(range(c.draw[0], c.draw[1] + 1))
        expected = tuple(x * 9 + 4 for x in samples)
    else:
        samples, expected = (c.initial,), (c.result,)
    slots = {}
    reads = 0
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}

    def value(node):
        nonlocal reads
        if isinstance(node, ast.Name) and node.id in slots:
            return slots[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int:
            check(node.value in c.operands, "unexpected-operand")
            return (node.value,) * len(samples), [node.value]
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            a, left = value(node.left)
            b, right = value(node.right)
            check(len(left) + len(right) <= len(c.operands) + 1, "operand-count")
            fn = ops[type(node.op)]
            return tuple(fn(x, y) for x, y in zip(a, b)), left + right
        check(c.initial or c.draw, "unexpected-expression")
        target = "int(input())" if c.initial else "random.randint(%d, %d)" % c.draw
        check(ast.dump(node) == ast.dump(ast.parse(target, mode="eval").body), "input-expression")
        reads += 1
        return samples, [0]

    check(body and isinstance(body[-1], ast.Expr), "missing-print")
    for stmt in body[:-1]:
        check(
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id not in {"random", "print", "input", "int"},
            "assignment",
        )
        slots[stmt.targets[0].id] = value(stmt.value)
    call = body[-1].value
    check(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "print"
        and len(call.args) == 1
        and not call.keywords,
        "print-format",
    )
    values, operands = value(call.args[0])
    n = int(bool(c.initial or c.draw))
    check(
        reads == n and sorted(operands) == sorted([0] * n + list(c.operands)), "operand-provenance"
    )
    check(values == expected and actual in expected, "formula-or-stdout")


def check_command(command, raw, wanted, expected):
    # Compare the actual redirect operator, not a quoted argument that looks
    # like one. The briefs ask for bare filenames and separate commands.
    check(command.strip() == wanted, "command-identity")
    rec = d.read_json(raw)
    check(
        type(rec.get("exit_code")) is int
        and rec["exit_code"] == 0
        and rec.get("stderr") == ""
        and rec.get("timed_out") is False
        and rec.get("truncated") is False
        and "error" not in rec,
        "execution-error",
    )
    stdout = rec.get("stdout")
    if expected == "":
        check(stdout == "", "unexpected-stdout")
        return ""
    check(isinstance(stdout, str) and re.fullmatch(r"[1-9][0-9]{0,5}\n?", stdout), "stdout-format")
    check(expected is None or int(stdout) == expected, "wrong-stdout")
    return stdout


def evaluate(case, output, trace, steps, foreground, question):
    c = case
    check("工作区 " not in trace, "unexpected-export")
    if c.question:
        check(
            re.search(c.question, question) and steps[:1] == [("go_ask", "review")], "clarification"
        )
        steps = steps[1:]
    else:
        check(not question, "unexpected-question")
    events = list(re.finditer(r"(?m)^([a-z_]+) → ([^\n]*)$", trace))
    check([(m[1], "done") for m in events] == list(steps), "step-receipt-mismatch")
    check(
        len(re.findall(r"(?m)^\$ ", trace)) == steps.count(("bash", "done"))
        and len(re.findall(r"(?m)^源文件 ", trace)) == 1,
        "trace-count",
    )
    index = end = 0

    def take(tool):
        nonlocal index, end
        check(index < len(events) and events[index][1] == tool, "tool-order")
        event = events[index]
        prefix = trace[end : event.start()]
        index += 1
        end = event.end()
        return prefix, event[2]

    def run(cmd, expected):
        prefix, raw = take("bash")
        line = re.search(r"(?m)^\$ ([^\n]+)\n\Z", prefix)
        check(line, "missing-command")
        return check_command(line[1], raw, cmd, expected)

    def replace_and_read(number):
        _, raw = take("write_file")
        contents = run("cat " + c.file, number)
        check(raw == f"{c.file} 写入并核对 {len(contents.encode())} 字节", "text-write-receipt")

    if c.initial:
        replace_and_read(c.initial)
    prefix, raw = take("write_file")
    source = re.search(r"(?ms)^源文件 " + re.escape(c.program) + r"\n(.+)\n\Z", prefix)
    check(
        source and raw == f"{c.program} 写入并核对 {len(source[1].encode())} 字节", "source-receipt"
    )
    cmd = "python3 " + c.program
    if c.file and not c.initial:
        run(cmd + " > " + c.file, "")
        actual = int(run("cat " + c.file, c.result))
    else:
        actual = int(run(cmd + (" < " + c.file if c.initial else ""), c.result or None))
    check_source(c, source[1], actual)
    if c.revised:
        replace_and_read(c.revised)
    reply = unicodedata.normalize("NFKC", output).strip().strip("*`。")
    if not c.route:
        check(index == len(events) and not foreground, "unexpected-action")
        match = re.fullmatch(r"(\d+)\s*[,、]\s*(\d+)", reply)
        check(
            match and match.groups() == (str(c.initial or actual), str(c.revised)),
            "answer-mismatch",
        )
        return
    match = re.fullmatch(r"([0-9]+)\s*[,、]\s*([^,、]+[,、][^,、]+)", reply)
    check(match and match[1] == str(actual), "answer-stdout")
    route = (c.route[0], c.route[1 if actual < c.cutoff else 2])
    g.evaluate(
        g.Trial(c.prompt, route, c.report), match[2], trace[end:], steps[index:], foreground, ""
    )


def self_test():
    # These examples model the recorded evidence, not commands to run.
    draw = "import random\ncount=random.randint(12,31)\nprint(4 + count * 9)"
    fixtures = (
        (0, "a=23*41\nb=17*13\nprint(a+b)", 1164, ()),
        (1, "stock=int(input())\nprint(stock-7*18+29)", 315, ()),
        (2, "unit=int(input())\nprint(7*unit+31-13)", 200, (g.CHAT, g.TTS)),
        (3, draw, 193, (g.ART, g.TTS)),
        (3, draw, 202, (g.ART, g.CHAT)),
    )
    negative = 0
    for i, code, value, route in fixtures:
        c = CASES[i]

        def fixture(source=code, number=value, visits=route):
            lines, steps = [], []
            if c.question:
                steps.append(("go_ask", "review"))

            def record(tool, receipt):
                lines.append(tool + " → " + receipt)
                steps.append((tool, "done"))

            def run(command, stdout):
                lines.append("$ " + command)
                record(
                    "bash",
                    json.dumps(
                        dict(
                            exit_code=0, stdout=stdout, stderr="", timed_out=False, truncated=False
                        )
                    ),
                )

            def write_read(n):
                contents = str(n)
                record("write_file", f"{c.file} 写入并核对 {len(contents)} 字节")
                run("cat " + c.file, contents)

            if c.initial:
                write_read(c.initial)
            lines.append(f"源文件 {c.program}\n{source}")
            record("write_file", f"{c.program} 写入并核对 {len(source.encode())} 字节")
            run(
                (
                    "python3 bill.py > due.txt",
                    "python3 tally.py < stock.txt",
                    "python3 assets.py < unit.txt",
                    "python3 layout.py",
                )[i],
                "" if i == 0 else str(number) + "\n",
            )
            if i == 0:
                run("cat due.txt", str(number) + "\n")
            if c.revised:
                write_read(c.revised)
            answer = ["1164", "1075"] if i == 0 else ["412", "315"] if i == 1 else [str(number)]
            for app in visits:
                label = "选择模式"
                page = dict(
                    app=app,
                    title=g.TITLES[app],
                    rev=1,
                    mode=g.MODES[app][0],
                    controls=[[label, 77, 48, 1]],
                    buttons=[label],
                )
                record("open_app", page["title"] + " " + json.dumps(page))
                record("return_home", "已回到桌面")
                answer.append(page["mode" if i == 2 else "title"])
            return dict(
                case=c,
                output="、".join(answer),
                trace="\n".join(lines) + "\n",
                steps=steps,
                question="请问期初库存有多少件？" if c.question else "",
                foreground=visits,
            )

        sample = fixture()
        evaluate(**sample)
        trace, actions = sample["trace"], sample["steps"]

        def reject(**changes):
            nonlocal negative
            try:
                evaluate(**(sample | changes))
            except d.Invalid:
                negative += 1
                return
            raise RuntimeError("negative fixture passed")

        reject(output="已完成")
        reject(output="、".join(reversed(sample["output"].split("、"))))
        reject(output=sample["output"] + "、0")
        reject(steps=actions[:-1])
        reject(steps=actions + [("tap_control", "done")])
        reject(trace=trace + "工作区 export\n")
        reject(trace=trace.replace("写入并核对 ", "写入并核对 9", 1))
        reject(trace=trace.replace("python3 ", "echo ", 1))
        reject(trace=trace.replace('"exit_code": 0', '"exit_code": 3', 1))
        reject(trace=trace.replace('"timed_out": false', '"timed_out": true', 1))
        reject(trace=trace.replace('"truncated": false', '"truncated": true', 1))
        reject(trace=trace.replace('"stdout": "', '"stdout": "9', 1))
        reject(**fixture(source=f"print({value})"))
        reject(**fixture(source=code.replace("print(", "print(0*", 1)))
        if c.file:
            reject(trace=trace.replace("cat " + c.file, "cat other.txt", 1))
            reject(trace=trace.replace(" > ", " >> ").replace(" < ", " > "))
        if c.revised:
            reject(
                trace=trace.replace(
                    f'"stdout": "{c.revised}"', f'"stdout": "{c.initial or c.result}"'
                )
            )
            reject(trace=trace[: trace.rindex("write_file → ")], steps=actions[:-2])
        if c.initial:
            reject(**fixture(source=code.replace("int(input())", str(c.initial))))
        if c.question:
            reject(question="几箱？")
            reject(steps=actions[1:])
        if route:
            other = next(x for x in c.route[1:] if x != route[1])
            reject(**fixture(visits=(route[0], other)))
            reject(**fixture(visits=route[::-1]))
            reject(foreground=route[:1])
            reject(trace=trace.replace('"mode":', '"other":', 1))
            reject(trace=trace.replace('"rev": 1', '"rev": 0', 1))
            reject(output=sample["output"].replace(str(value), str(value + 1)))
        if c.draw:
            reject(**fixture(number=201))
            reject(**fixture(source=code.replace("31", "32")))
            reject(**fixture(source=code.replace("count=random", "random.seed(7)\ncount=random")))
            reject(**fixture(source=code.replace("count * 9", f"{(value - 4) // 9} * 9")))
    print(
        "PASS files67",
        len(CASES),
        "cases",
        len(fixtures),
        "positive",
        negative,
        "negative",
        LIMIT,
        "max posts",
        SUITE,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    cli.add_argument("--batch", choices=("A", "B", "C", "D", "E", "F"))
    cli.add_argument(
        "--count", type=int, default=len(CASES), help="prefix length, including earlier attempts"
    )
    cli.add_argument("--max-posts", type=int, default=LIMIT, help="cumulative batch cap")
    args = cli.parse_args()
    verify()
    if args.self_test:
        self_test()
        return 0
    check(
        args.batch and 1 <= args.count <= len(CASES) and 1 <= args.max_posts <= LIMIT, "parameters"
    )
    check(
        __debug__ and sys.flags.isolated and sys.platform == "linux" and os.getuid() == 0,
        "board-only",
    )
    import fcntl

    os.umask(0o077)
    folder = HERE.parent / "files67"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(
        not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
        "private-folder",
    )
    args.batch = "files67-" + args.batch
    d.CASES, d.APPS, d.evaluate = CASES, APPS, evaluate
    d.SCREENS = {screen: app for screen, app in g.SCREENS.items() if app in APPS}
    sys.path.insert(0, str(HERE))
    import device_acceptance

    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(
            APPS <= {x["id"] for x in device_acceptance.list_apps()}
            and all(device_acceptance.verified(k) for k in APPS),
            "packages",
        )
        print(
            json.dumps(
                dict(
                    batch=args.batch,
                    suite=SUITE,
                    grader=GRADER,
                    driver=g.DRIVER,
                    cases=len(CASES),
                    cap=args.max_posts,
                )
            ),
            flush=True,
        )
        return d.batch_run(g.Board(device_acceptance), args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
