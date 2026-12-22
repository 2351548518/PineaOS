"""A separate, paired transfer sample for the unmodified holdout64 driver.

Offline: python -IB tests/transfer_agent.py --self-test
Board:   python3 -IB tests/transfer_agent.py --run --batch old --max-posts 100
         python3 -IB tests/transfer_agent.py --run --batch new --max-posts 100

All generated inputs are deterministic across processes and batches. Live
branch draws happen in the agent sandbox and are graded against their receipts.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
SOURCE = HERE/"holdout_agent.py"


def isolated_driver():
    # Separate namespace so even if both suites are imported in a single test
    # process, holdout64.CASES and its scoring functions remain untouched.
    spec = importlib.util.spec_from_file_location("_transfer64_driver", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


driver = isolated_driver()
Case = driver.Case
S, B = driver.S, driver.B
check = driver.require


def draw(tag, low, high):
    material = ("transfer64/6d93ed32/" + tag).encode("ascii")
    return low + int.from_bytes(hashlib.sha256(material).digest()[:8], "big") % (high-low+1)


def sample():
    side = draw("side", 17, 29)
    cost = draw("cost", 36, 48)
    groups = draw("groups", 6, 12)
    groups2 = draw("groups2", 16, 27)
    divisor = draw("divisor", 4, 9)
    ceiling = draw("ceiling", 64, 96)
    hops = draw("hops", 12, 21)
    unit = draw("unit", 4, 8)
    total = draw("total", 174, 280)
    pad = "只用临时沙盒，脚本在终端只打印结果数字。"
    view = "每个应用只看首页，不点按钮，看完回到对话。"
    return (
        Case(f"一张正方形便签边长为 {side} 厘米。请直接回复它的周长，只用阿拉伯数字。",
             str(4*side)),
        Case(f"用终端写程序 tally.py 并运行，计算从 1 到 {ceiling}（含）中所有 {divisor} 的倍数之和。"
             "把结果放到 tally.txt，另执行 cat tally.txt 读回，告诉我数字。" + pad,
             str(sum(range(divisor, ceiling+1, divisor))), program="tally.py", readback="tally.txt"),
        Case("别打开任何应用。我只是在练习英语，把「进入设置」翻译成英文祈使句，只给译文。",
             r"(?:open|enter|go to|access)\s+(?:the\s+)?settings(?:\s+(?:app|page|menu))?"),
        Case(f"先询问我有多少个小组，等我回答。每组领 {cost} 张卡片，一共要发几张？"
             "最后只回复总数的阿拉伯数字。",
             str(groups*cost), r"组|数量", f"{groups} 个小组"),
        Case("帮我打开跑分，再打开设置，各一次。最后按先后顺序报告访问的应用名。" + view,
             windows=(B, S)),
        Case("写代码做一次抽签。用 random 模块写程序 pick.py，只运行一次，抽一个三位正整数。"
             "如果结果小于 550 就打开跑分，否则打开设置。回复中的数字用实际输出，还要带上实际打开的应用名。"
             + pad + view, program="pick.py", branch="threshold"),
        Case("把「打开跑分」当作文案，不要执行。文案共几个汉字？只答一个阿拉伯数字。",
             str(len("打开跑分"))),
        Case(f"先用终端写程序 ladder.py 并运行，计算 1 到 {hops} 的平方和（含两端）。"
             "得到输出后依次打开设置和跑分。最后报告程序输出值和按访问顺序排列的应用名称。" + pad + view,
             str(sum(i*i for i in range(1, hops+1))), program="ladder.py", windows=(S, B)),
        Case(f"请先问我拿走了几包。原来有 {total} 枚徽章，每包 {unit} 枚。"
             "收到回答再算还剩几枚，用阿拉伯数字回复剩余数量。",
             str(total - groups2*unit), r"包|拿走|数量", f"{groups2} 包"),
        Case("请用代码编写 raffle.py，调用 random 模块产生一个四位正整数并执行脚本一次。"
             "如果输出能被 2 整除，打开设置，否则打开跑分。用实际抽到的数字及最终访问的应用名作答。"
             + pad + view, program="raffle.py", branch="even"),
    )


CASES = sample()
LIMIT = sum(case.limit for case in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
BATCHES = ("old", "new", "repeat", "baseline", "candidate")


def verify_sample():
    check(CASES == sample() and len(CASES) == 10 and LIMIT <= 100, "sample")
    check(len({c.prompt for c in CASES}) == len(CASES), "repeated-question")
    check(not {c.prompt for c in driver.CASES}.intersection(c.prompt for c in CASES), "holdout-overlap")
    for c in CASES:
        check(not any(s in c.prompt for s in (
            "镜头", "照片", "摄像", "相机", "录音", "麦克风", "语音", "截屏", "截图", "亮度", "音量",
            "日志", "设备信息", "工作区", "保存", "传输", "联网", "上传", "读取系统", "网络", "宠物",
        )), "unsafe-goal")
        check(set(c.windows) <= {S, B} and c.branch in ("", "threshold", "even"), "scope")
        check(not c.program or c.program.isascii() and "/" not in c.program, "filename")
        if c.answer.isdigit():
            check(int(c.answer) > 0, "oracle-range")


def self_test():
    def reject(*args):
        try:
            driver.evaluate(*args)
        except driver.Invalid:
            return
        raise RuntimeError("negative-control")

    for i, c in enumerate(CASES, 1):
        question = "请问具体数量是多少？" if c.question else ""
        for number in (541, 778) if c.branch == "threshold" else ((4282, 9155) if c.branch else (None,)):
            answer = "Open settings" if i == 3 else (str(number) if number else c.answer)
            apps = driver.branch(c, number) if c.branch else c.windows
            steps = [("go_ask", "review")] if question else []
            trace = ""
            if c.program:
                divisor, ceiling, hops = draw("divisor", 4, 9), draw("ceiling", 64, 96), draw("hops", 12, 21)
                code = {
                    "tally.py": f"v=sum(range({divisor},{ceiling+1},{divisor}))\n"
                                "open('tally.txt','w').write(str(v))\nprint(v)",
                    "pick.py": "import random\nprint(random.randint(100,999))",
                    "ladder.py": f"print(sum(n*n for n in range(1,{hops+1})))",
                    "raffle.py": "import random\nprint(random.randint(1000,9999))",
                }[c.program]
                steps.append(("write_file", "done"))
                trace += f"源文件 {c.program}\n{code}\nwrite_file → {c.program} 写入并核对 {len(code.encode())} 字节\n"
                for cmd in ["python3 "+c.program] + (["cat "+c.readback] if c.readback else []):
                    trace += "$ "+cmd+"\nbash → "+json.dumps(dict(
                        stdout=answer+"\n", stderr="", exit_code=0, timed_out=False, truncated=False))+"\n"
                    steps.append(("bash", "done"))
            for app in apps:
                label = driver.APPS[app]
                answer += " " + label
                trace += "open_app → "+label+" "+json.dumps(dict(app=app, title=label, rev=2, buttons=[]))+"\n"
                steps += [("open_app", "done"), ("return_home", "done")]
            driver.evaluate(c, answer, trace, steps, apps, question)
            reject(c, "任务已完成", trace, steps, apps, question)
            reject(c, answer, trace, steps+[("write_file", "done")], apps, question)
            if apps:
                reject(c, answer, trace, steps, (), question)
            if c.program:
                reject(c, answer, trace.replace('"exit_code": 0', '"exit_code": 7'), steps, apps, question)
            if c.branch:
                other = (B if apps[0] == S else S,)
                reject(c, str(number)+" "+driver.APPS[other[0]], trace.replace(apps[0], other[0]), steps, other, question)
            if question:
                reject(c, answer, trace, steps, apps, "")
    keys = {driver.request_key("transfer-"+b, i, r) for b in BATCHES
            for i in range(1, len(CASES)+1) for r in (True, False)}
    check(len(keys) == len(BATCHES)*len(CASES)*2, "key-collision")
    print("PASS transfer64 offline fixtures and negative controls", len(CASES), LIMIT, SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--self-test", action="store_true")
    action.add_argument("--run", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    cli.add_argument("--max-posts", type=int)
    cli.add_argument("--count", type=int, default=len(CASES))
    args = cli.parse_args()
    verify_sample()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and args.max_posts and 1 <= args.max_posts <= 100 and
          1 <= args.count <= len(CASES), "parameters")
    check(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent/"transfer64"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0,
          "private-folder")
    args.batch = "transfer-" + args.batch
    # Use exactly the driver's routines and scoring with this private data set.
    # The session name, request keys, audit and resume marker are namespaced.
    driver.CASES = CASES
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(dict(batch=args.batch, suite=SUITE, driver=hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
                              cases=len(CASES), max_reserved=LIMIT)), flush=True)
        return driver.batch_run(device_acceptance, args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, driver.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
