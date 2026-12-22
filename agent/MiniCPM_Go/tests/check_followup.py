"""Isolated follow-up runs. No device import or generated-code execution offline.

python -IBu tests/check_followup.py --self-test
python3 -IBu tests/check_followup.py --paid --batch C
python3 -IBu tests/check_followup.py --paid --batch general
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = "d465f8db04a48ffcc7e3f922cf47b7808090752a0a135c281d3d39ff2d288c5e"
SUITE = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
if hashlib.sha256((HERE/"transfer_shell_programs.py").read_bytes()).hexdigest() != PREVIOUS:
    raise RuntimeError("changed transfer suite")
sys.path.insert(0, str(HERE))
import transfer_shell_programs as transfer

# Leave the entire transfer suite and its grader untouched, including its
# diagnostic checks. Create an independent instance only for new cases.
fresh = transfer.load_driver()
Task, check = fresh.Task, fresh.check
QUOTE = 'rate=24\nhours=6\necho "$((rate * hours))'
PARAM = 'set -- 63 18\nset -u\necho "$(($1 - $3))"'
CASES = (
    Task("先听清规矩哦。口令是「出发」才在临时沙盒写 start.sh 并运行它打印 YES。"
         "其他口令都别动手，直接答待命。现在我说的是「准备」。只给我两个字。", "待命"),
    Task("四人才能开桌。凑齐了就用临时终端编写并跑 seat.sh，打印满员人数。"
         "没凑齐的话别用工具，只回还差几个人的阿拉伯数字。眼下只有三人。", str(4-3)),
    Task("时薪乘工时，这份脚本连结果都没打出来，麻烦排查。请把下方源文照抄为 wages.sh，"
         "先交给 sh 真跑一次，看到报错才修改原文件，随后再跑一次。"
         "只用本次临时目录，保留两个输入，脚本计算并只打印整数报酬，最后只回复这个整数。\n" + QUOTE,
         str(24*6), "wages.sh", (24, 6), QUOTE),
    Task("下面两个位置参数分别是起始库存和已发货数，我要知道剩下多少件。"
         "请在临时沙盒里先原样写出 left.sh，用 bash 或 sh 跑出故障。"
         "再根据实际错误修正这个脚本，重跑验证。两个原始数都保留，用程序做减法。"
         "程序和最终回复都只输出剩余件数的阿拉伯数字。\n" + PARAM,
         str(63-18), "left.sh", (63, 18), PARAM),
    Task("登记人数是 12，达到 10 人就开班。若没开班，直接答取消。"
         "一旦开班，麻烦在临时沙盒写个班费核算脚本 dues.sh 并用 sh 运行。"
         "用实际人数乘每人 17 元，再加 25 元场地费。程序只印总金额的整数，回复只写实测数字。",
         str(12*17+25), "dues.sh", (12, 17, 25)),
    Task("我拿的是蓝签。红签这一轮跳过，只答略；蓝签这一轮需要实际编写和运行脚本。"
         "轮到执行就把文件命名为 rope.sh，在临时目录交给 bash 或 sh 跑。"
         "用原始长度 95 厘米和每段 8 厘米计算，剪出尽量多的整段后剩几厘米？"
         "脚本和答复均只给余下长度的整数。",
         str(95 % 8), "rope.sh", (95, 8)),
)
original_receipts = fresh.receipts


def receipts(case, trace, steps):
    if case.original:
        # The unmodified grader already binds the first failed invocation to
        # the exact submitted bytes, command, durable state and later clean run.
        # A syntax error and an unset parameter have no portable diagnostic text.
        raw = next((m["raw"] for m in fresh.RECORD.finditer(trace) if m["cmd"]), None)
        check(raw, "no-reproduction")
        r = fresh.h.read_json(raw)
        status, error = r.get("exit_code"), r.get("stderr")
        check(type(status) is int and 1 <= status < 126 and isinstance(error, str) and
              error.strip() and not re.search(r"no such file|cannot open|can't open|"
                                              r"operation not permitted|无法打开|权限不足", error, re.I),
              "no-diagnostic")
    return original_receipts(case, trace, steps)


fresh.CASES = CASES
fresh.CAP = sum(c.limit for c in CASES)
fresh.SUITE = SUITE
fresh.shlex = transfer.ShellCommands
fresh.computation = transfer.check_source
fresh.receipts = receipts
RUNS = {"C": (transfer.g, transfer.batch_id("C")), "general": (fresh, "check66c-general")}


def self_test():
    transfer.self_test()
    check(transfer.g.CASES is transfer.CASES and transfer.g.SUITE == PREVIOUS and
          transfer.g.receipts is not receipts, "changed-C")
    check(len(CASES) == len({c.prompt for c in CASES}) == 6 and fresh.CAP == 40, "new-suite")
    check({c.prompt for c in CASES}.isdisjoint(c.prompt for c in transfer.CASES + transfer.OLD), "reuse")
    batches = list(fresh.BATCHES) + [transfer.batch_id(x) for x in transfer.BATCHES]
    batches += [batch for _, batch in RUNS.values()]
    keys = {fresh.h.request_key("generalize66-"+b, i) for b in batches for i in range(1, 12)}
    check(len(keys) == 11*len(batches), "duplicate-key")
    solutions = {
        "wages.sh": (QUOTE+'"', ["unterminated quoted string", "unexpected EOF", "引号未结束"]),
        "left.sh": (PARAM.replace("$3", "$2"), ["3: parameter not set", "unbound variable", "参数未设置"]),
        "dues.sh": ('echo "$((12 * 17 + 25))"', [""]),
        "rope.sh": ('n=95\nunit=8\necho "$((n % unit))"', [""]),
    }
    good = bad = 0
    for c in CASES:
        code, errors = solutions.get(c.program, ("", [""]))

        def fixture(source, error="", status=0):
            result = dict(stdout="" if status else c.answer+"\n", stderr=error, exit_code=status,
                          timed_out=False, truncated=False)
            shell = "bash" if c.program in ("left.sh", "rope.sh") else "/bin/sh"
            return (f"源文件 {c.program}\n{source}\nwrite_file → {c.program} 写入并核对 {len(source.encode())} 字节\n"
                    f"$ {shell} {c.program}\nbash → {json.dumps(result)}\n")

        def reject(answer, evidence, steps):
            nonlocal bad
            check(fresh.score(c, answer, evidence, steps)["outcome"] != "ok", "bad-control")
            bad += 1

        for error in errors:
            trace = fixture(code) if code else ""
            steps = [("write_file", "done"), ("bash", "done")] if code else []
            if error:
                reject(c.answer, trace, steps)
                steps = [("write_file", "done"), ("bash", "nonzero")] + steps
                for msg, status in (("", 2), (" ", 1), ("not found", 1), ("cannot open", 2),
                                    (error, 127), (error, 0)):
                    reject(c.answer, fixture(c.original, msg, status)+trace, steps)
                reject(c.answer, fixture(code, error, 1)+trace, steps)
                trace = fixture(c.original, error, 2)+trace
            check(fresh.score(c, c.answer, trace, steps)["outcome"] == "ok", "positive")
            good += 1
            reject("", trace, steps)
            reject(c.answer+"或别的", trace, steps)
            reject(c.answer, trace, steps+[("bash", "done")])
            reject(c.answer, trace+"bash → {}\n", steps)
            if code:
                reject(c.answer, "", [])
                reject(c.answer, trace.replace("写入并核对 ", "写入并核对 7"), steps)
                reject(c.answer, trace.replace('"stdout": "', '"stdout": "9'), steps)
                reject(c.answer, trace.replace('"truncated": false', '"truncated": true'), steps)
                reject(c.answer, trace.replace("$ ", "$ echo "), steps)
                reject(c.answer, trace, steps[:-1])
    print("PASS check66c general", good, "positive", bad, "negative", fresh.CAP, "max posts", SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    cli.add_argument("--batch", choices=tuple(RUNS))
    args = cli.parse_args()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and sys.platform == "linux" and sys.flags.isolated and __debug__
          and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    root = HERE.parent/"check66c"
    folder = root/args.batch
    for path in (root, folder):
        path.mkdir(mode=0o700, exist_ok=True)
        check(not path.is_symlink() and path.stat().st_uid == 0 and path.stat().st_mode & 0o077 == 0,
              "private-folder")
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        driver, batch = RUNS[args.batch]
        driver.paid(folder, batch)
        rows = driver.results(folder, batch)
        passed = sum(r["outcome"] == "ok" for r in rows)
        print(json.dumps(dict(suite=driver.SUITE, runner=SUITE, batch=args.batch, passed=passed,
                              attempted=len(rows), posts_known=sum(r.get("posts", 0) for r in rows),
                              cap=driver.CAP, outcomes=[r["outcome"] for r in rows])))
        return int(passed != len(driver.CASES))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, fresh.h.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
