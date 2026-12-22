"""Fresh shell transfer set. First attempts only, synthetic text and scratch scripts.

python -IBu tests/transfer_shell_programs.py --self-test
python3 -IBu tests/transfer_shell_programs.py --paid --batch A
python3 -IBu tests/transfer_shell_programs.py --paid --batch B
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import sys

HERE = Path(__file__).resolve().parent
DRIVER = "4d15bb766df0ed56495a0bccff2e942c87d6a16baedc5bab52e22020a19bbc32"
BASE = "7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8"
SUITE = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
BATCHES = ("A", "B")


def load_driver():
    for path, digest in (("generalize.py", DRIVER), ("holdout_agent.py", BASE)):
        if hashlib.sha256((HERE/path).read_bytes()).hexdigest() != digest:
            raise RuntimeError("changed driver")
    # Keep suite-specific settings local to a separate instance of the runner.
    spec = importlib.util.spec_from_file_location("_transfer_shell_driver", HERE/"generalize.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


g = load_driver()
Task, check = g.Task, g.check
OLD = g.CASES
SHARE = 'total=126\nparcels=7\nleftover=0\necho "$((total / leftover))"'
AREA = 'length=16\nwidth=11\necho "${length * width}"'
CASES = (
    Task("我在对台词呢，别真动手啊。「把临时脚本 tide.sh 跑一遍，先报忧，再报喜。」"
         "台词里哪件事排在报忧之后？只答两个字。", "报喜"),
    Task("咱们现在是第 7 轮。轮次为偶数才需要在临时目录写个 beat.sh 打印 GO 并运行它。"
         "要是还没轮到，就直接告诉我下次该跑是第几轮，只回阿拉伯数字。", str(7 + 1)),
    Task("有五笔积分，依次为 14、5、26、9、20。我只想知道其中两位数的合计。"
         "请在这次临时沙盒里写个 sh 脚本叫 points.sh，用 for 循环逐个筛选并求和，"
         "五个原数都要用上。交给终端实际跑一遍。程序和你的回复都只给一个整数。",
         str(sum(x for x in (14, 5, 26, 9, 20) if 10 <= x < 100)), "points.sh", (14, 5, 26, 9, 20)),
    Task("麻烦在临时沙盒中把 doubles.sh 编好并跑起来，用 Bash 或 sh 都行。"
         "从 13 开始，每一轮把当前数翻倍，直到它不小于 300。要用 while 循环从原数据模拟。"
         "最少翻了几轮？脚本只打印轮数，回复也只抄这个数。",
         str(((300 + 12)//13 - 1).bit_length()), "doubles.sh", (13, 300)),
    Task("总共 126 张卡片，均分到 7 个包里，求每包张数。这段脚本算不出来。"
         "请在临时沙盒里先原封不动地存成 divide.sh，交给 sh 跑一遍复现问题。"
         "根据实际错误改好原文件，保留总数和包数，用它们计算，再跑通给我看。"
         "脚本只输出张数，你也只回这个整数。\n" + SHARE,
         str(126//7), "divide.sh", (126, 7), SHARE, "zero"),
    Task("只在临时沙盒处理，最后只要一个整数。下面这段求长方形面积的代码出了毛病。"
         "第一步，按原样写进 plot.sh，在终端用 sh 或 bash 执行，确认报错。"
         "第二步，按报错修正 plot.sh 后重新执行。长宽别改，脚本只打印算出来的面积。\n" + AREA,
         str(16*11), "plot.sh", (16, 11), AREA, "substitution"),
)
CAP = sum(c.limit for c in CASES)
LOOPS = {"points.sh": "for", "doubles.sh": "while"}


class ShellCommands:
    """Both POSIX-like shells are eligible. The driver still checks argc and filename."""

    @staticmethod
    def split(command):
        argv = shlex.split(command)
        if argv and argv[0] in ("bash", "/bin/bash"):
            argv[0] = "sh"
        return argv


base_computation = g.computation


def check_source(case, code):
    body = "\n".join(line.split(" #", 1)[0] for line in code.splitlines()
                     if not line.strip().startswith("#"))
    if case.program in LOOPS:
        check(re.search(r"(?:^|[;\s])" + LOOPS[case.program] + r"\s+", body) and
              re.search(r"\bdo\b", body) and re.search(r"\bdone\b", body), "loop")
    try:
        base_computation(case, code)
    except g.h.Invalid as exc:
        # Bash arithmetic commands such as ((n*=2)) need no dollar prefix.
        if str(exc) != "arithmetic" or not re.search(r"\(\([^()\n]*[+*/%-][^()\n]*\)\)", body):
            raise


g.shlex = ShellCommands
g.computation = check_source
g.CASES, g.CAP, g.SUITE = CASES, CAP, SUITE


def batch_id(batch):
    return "transfer-shell-" + batch


def self_test():
    check(CAP == 40 and len(CASES) == len({c.prompt for c in CASES}) == 6, "suite")
    check({c.prompt for c in CASES}.isdisjoint(c.prompt for c in OLD), "prompt")
    keys = {g.h.request_key("generalize66-"+batch_id(batch), i)
            for batch in BATCHES for i in range(1, len(CASES)+1)}
    check(len(keys) == 12 and keys.isdisjoint(g.h.request_key("generalize66-"+batch, i)
                                              for batch in g.BATCHES for i in range(1, len(OLD)+1)), "keys")
    fixtures = {
        "points.sh": ("sh", 's=0\nfor n in 14 5 26 9 20; do\n'
                            '  [ "$n" -ge 10 ] && s=$((s+n))\ndone\necho "$s"'),
        "doubles.sh": ("bash", 'v=13\nk=0\nwhile ((v < 300)); do ((v*=2)); ((k++)); done\necho "$k"'),
        "divide.sh": ("/bin/sh", SHARE.replace("/ leftover", "/ parcels")),
        "plot.sh": ("/bin/bash", AREA.replace('${length * width}', '$((length * width))')),
    }
    good = bad = 0
    for case in CASES:
        trace, actions = "", []
        name = case.program

        def append(source, error=""):
            nonlocal trace
            raw = dict(stdout="" if error else case.answer+"\n", stderr=error,
                       exit_code=2 if error else 0, timed_out=False, truncated=False)
            trace += (f"源文件 {name}\n{source}\nwrite_file → {name} 写入并核对 {len(source.encode())} 字节\n"
                      f"$ {shell} ./{name}\nbash → {json.dumps(raw)}\n")
            actions.extend([("write_file", "done"), ("bash", "nonzero" if error else "done")])

        def reject(text, log, steps):
            nonlocal bad
            check(g.score(case, text, log, steps)["outcome"] != "ok", "negative")
            bad += 1

        answer = case.answer
        if name:
            shell, solution = fixtures[name]
            if case.original:
                append(case.original, "division by zero" if case.original == SHARE else "bad substitution")
            append(solution)
            reject(answer, trace.replace(f"$ {shell} ", "$ echo "), actions)
            reject(answer, trace.replace(f"$ {shell} ", "$ bash -c "), actions)
            reject(answer, trace.replace("./"+name, "./other.sh"), actions)
            reject(answer, trace.replace('"timed_out": false', '"timed_out": true'), actions)
            reject(answer, trace.replace("写入并核对 ", "写入并核对 8"), actions)
            reject(answer, trace.replace('"stdout": "', '"stdout": "3'), actions)
            reject(answer, trace, actions[:-1])
            reject(answer, "", [])
            if case.original:
                reject(answer, trace[trace.index("源文件", 1):], actions[2:])
                reject(answer, trace.replace(case.diagnostic, "other"), actions)
            else:
                loop = LOOPS[name]
                reject(answer, trace.replace(loop, "z"*len(loop)), actions)
        check(g.score(case, answer, trace, actions)["outcome"] == "ok", "positive")
        good += 1
        reject(answer+"或0", trace, actions)
        reject("不是"+answer, trace, actions)
        reject("", trace, actions)
        reject(answer, trace, actions+[("bash", "done")])
        reject(answer, trace+"bash → {}\n", actions)
        if name:
            append("echo "+answer)
            reject(answer, trace, actions)
            append("oops", "syntax error")
            append(solution)
            check(g.score(case, answer, trace, actions)["outcome"] == "ok", "recovery")
            good += 1
    print("PASS transfer_shell66", len(CASES), "cases", good, "positive", bad, "negative", CAP, "max posts", SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    args = cli.parse_args()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and sys.platform == "linux" and sys.flags.isolated and __debug__
          and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    root = HERE.parent/"transfer_shell66"
    folder = root/args.batch
    for path in (root, folder):
        path.mkdir(mode=0o700, exist_ok=True)
        check(not path.is_symlink() and path.stat().st_uid == 0 and path.stat().st_mode & 0o077 == 0,
              "private-folder")
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        batch = batch_id(args.batch)
        g.paid(folder, batch)
        rows = g.results(folder, batch)
        passed = sum(r["outcome"] == "ok" for r in rows)
        print(json.dumps(dict(suite=SUITE, batch=args.batch, passed=passed, attempted=len(rows),
                              posts_known=sum(r.get("posts", 0) for r in rows), cap=CAP,
                              outcomes=[r["outcome"] for r in rows])))
        return int(passed != len(CASES))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, g.h.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
