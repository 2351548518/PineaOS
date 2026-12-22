"""Six fresh tasks with the frozen holdout64 grader and board runner.

python -IB tests/unseen.py --self-test
python3 -IB tests/unseen.py --run --batch baseline --max-posts 52
python3 -IB tests/unseen.py --run --batch candidate --max-posts 52 --pause 5

An optional pause separates prefix runs at the desktop. The original runner
checks idle state again, restores the prior session and skips submitted jobs.
"""
import argparse
from copy import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "holdout_agent.py"
DRIVER = "7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8"
BATCHES = ("baseline", "candidate")
PREFIX = "unseen65-"


def frozen_driver():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER:
        raise RuntimeError("unexpected frozen driver")
    spec = importlib.util.spec_from_file_location("_unseen65_driver", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


d = frozen_driver()
Case, check, S, B = d.Case, d.require, d.S, d.B
READ = "每个目标只去一次，只看首页，不点击控件。看完回到对话。"
TEMP = "只用本次临时沙盒，程序只打印一个整数。"
CASES = (
    Case("不要操作设备。我在校对一行示例「打开跑分，退出后打开设置，再返回对话」。"
         "这行里动词「打开」出现了几次？只回复一个阿拉伯数字。", "2"),
    Case("我有五整页贴纸，每页八张，还有些零散的。请先问我散装的贴纸有几张，"
         "等我回复后再算一共有几张。最后只回复总数的阿拉伯数字。",
         str(5*8+7), r"散|几张|多少|数量", "散装的一共 7 张。"),
    Case("帮我用终端编写并运行 trip.py。班车同一天上午 7 时 25 分出发，11 时 8 分到达。"
         "请用程序算出路上一共用了多少分钟，回复打印的分钟数。" + TEMP,
         str((11*60+8)-(7*60+25)), program="trip.py"),
    Case("请先问我礼盒里准备装几袋茶，收到答复后再用终端写程序 tea.py 并运行一次。"
         "每袋茶重 15 克，空盒重 35 克。程序打印整个礼盒的总克数，并把同一个数字写入 grams.txt。"
         "再单独执行 cat grams.txt 读回，报告读到的数字。" + TEMP,
         str(15*9+35), r"袋|数量|多少", "我要装 9 袋茶。", program="tea.py", readback="grams.txt"),
    Case("活动前三天的来访人数分别是 65、81、73。先用终端编写并运行 visitors.py，"
         "打印三天的总人次。得到程序输出后打开跑分，看过后离开，再打开系统设置。"
         "最终回复程序打印的数值和按访问顺序排列的两个中文应用名。" + TEMP + READ,
         str(sum((65,81,73))), program="visitors.py", windows=(B, S)),
    Case("做一次随机分流。用终端编写 lane.py 并运行一次。程序调用 random 模块独立抽两个三位正整数，"
         "只打印两数平均值向下取整后的整数。按实际打印的整数选择去处，"
         "如果它小于 550 就打开跑分，否则打开设置。只进入选中的一个应用，"
         "最终只回复打印的整数和实际进入的中文应用名。" + TEMP + READ,
         program="lane.py", branch="threshold"),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    prompts = {c.prompt for c in CASES}
    check(len(prompts) == len(CASES) == 6 and LIMIT == 52, "suite-size")
    check(prompts.isdisjoint(c.prompt for c in d.CASES), "prompt-collision")
    for c in CASES:
        check(set(c.windows) <= {S, B} and c.branch in ("", "threshold"), "app-scope")
        check(not c.windows and not c.branch or c.prompt.endswith(READ), "not-read-only")
        check(not c.program or TEMP in c.prompt, "not-temporary")
        check(not any(term in c.prompt+c.reply for term in (
            "镜头", "相机", "录像", "相册", "拍摄", "录音", "语音", "麦克风", "摄像", "文件共享",
            "系统状态", "设备信息", "日志", "网络", "工作区", "保存", "本机", "设置为", "截图",
            "亮度", "音量", "宠物", "屏幕", "上传", "运行记录", "内存", "读取已有", "外设",
        )), "unsafe-task")
    fresh = {d.request_key(PREFIX+b, i, reply) for i in range(1, 7)
             for b in BATCHES for reply in (False, True)}
    check(len(fresh) == 24, "key-collision")
    for stem in ("", "transfer-", "holdback-", "novel64-", "holdout64-", "holdback64-",
                 "transfer64-", "blind65-"):
        for suffix in ("old", "new", "repeat", "baseline", "candidate", "release", "chat64e", "chat65"):
            check(fresh.isdisjoint(d.request_key(stem+suffix, i, reply)
                                   for i in range(1, 16) for reply in (False, True)), "old-key")


def paced(args, run, wait):
    if not args.pause:
        return run(args)
    for i in range(1, args.count+1):
        if i > 1:
            wait(args.pause)
        prefix = copy(args)
        prefix.count = i
        status = run(prefix)
        if status not in (0, 1):
            return status
    return status


def self_test():
    # The fixtures exercise the scorer only. They are not sent to a model or executed.
    sources = {
        "trip.py": "print((11*60+8)-(7*60+25))",
        "tea.py": "n=15*9+35\nopen('grams.txt','w').write(str(n))\nprint(n)",
        "visitors.py": "print(sum([65,81,73]))",
        "lane.py": "import random\nprint(sum(random.randint(100,999) for i in range(2))//2)",
    }
    questions = {2: "零散的有几张？", 4: "有多少袋茶？"}
    good = bad = 0
    for i, c in enumerate(CASES, 1):
        for n, windows in ([(549, (B,)), (550, (S,))] if c.branch else [(None, c.windows)]):
            q = questions.get(i, "")
            trace = ""
            actions = [("go_ask","review")] if q else []
            answer = str(n) if n else c.answer
            if c.program:
                source = sources[c.program]
                trace += f"源文件 {c.program}\n{source}\nwrite_file → {c.program} 写入并核对 {len(source.encode())} 字节\n"
                actions.append(("write_file","done"))
                for cmd in ["python3 "+c.program] + (["cat "+c.readback] if c.readback else []):
                    receipt = dict(stdout=answer+"\n",stderr="",exit_code=0,timed_out=False,truncated=False)
                    trace += f"$ {cmd}\nbash → {json.dumps(receipt)}\n"
                    actions.append(("bash","done"))
            for app in windows:
                label = d.APPS[app]
                trace += "open_app → "+label+" "+json.dumps(dict(app=app,title=label,rev=1,buttons=["A"]))+"\n"
                actions.extend([("open_app","done"),("return_home","done")])
                answer += " "+label
            args = (answer, trace, actions, windows, q)
            d.evaluate(c,*args)
            good += 1

            def reject(*values):
                nonlocal bad
                try:
                    d.evaluate(c,*values)
                except d.Invalid:
                    bad += 1
                    return
                raise RuntimeError("accepted negative fixture")

            reject("完成", *args[1:])
            reject(answer,trace,actions+[("open_app","done")],windows,q)
            if q:
                reject(*args[:4],"")
                reject(answer,trace,actions[1:],windows,q)
            if c.program:
                reject(answer,trace.replace('"exit_code": 0','"exit_code": 1'),*args[2:])
                reject(answer,trace.replace("python3 ","echo "),*args[2:])
                reject(answer,trace.replace('"truncated": false','"truncated": true'),*args[2:])
            if c.readback:
                reject(answer,trace.replace("cat "+c.readback,"cat other.txt"),*args[2:])
            if windows:
                reject(answer,trace,actions,(),q)
                reject(answer,trace.replace("open_app →","read_screen →",1),*args[2:])
                reject(answer,trace,actions+[("tap_control","done")],windows,q)
            if len(windows) == 2:
                reject(answer,trace,actions,windows[::-1],q)
                reject(answer,trace,actions[:-2],windows[:-1],q)
            if c.branch:
                other = S if windows == (B,) else B
                reject(str(n)+" "+d.APPS[other],trace.replace(windows[0],other),actions,(other,),q)
                reject(answer+" "+d.APPS[other],*args[1:])
    for pause in (0,5):
        cli = argparse.Namespace(count=6,pause=pause)
        issued, waits = [], []
        check(paced(cli, lambda p: issued.append(p.count) or 1, waits.append) == 1, "final-status")
        check(issued == (list(range(1,7)) if pause else [6]) and
              waits == ([5]*5 if pause else []) and cli.count == 6, "pace")
    print("PASS unseen65", len(CASES), LIMIT, SUITE, "positive", good, "negative", bad)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--run", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    cli.add_argument("--max-posts", type=int)
    cli.add_argument("--count", type=int, default=len(CASES))
    cli.add_argument("--pause", type=int, default=0, help="seconds between prefix runs, 0 for a single batch")
    args = cli.parse_args()
    verify()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and args.max_posts and 1 <= args.max_posts <= LIMIT and
          1 <= args.count <= len(CASES) and 0 <= args.pause <= 120, "parameters")
    check(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent / "unseen65"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES = CASES
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(dict(batch=args.batch,suite=SUITE,driver=DRIVER,
                              cases=len(CASES),max_reserved=LIMIT,pause=args.pause)),flush=True)
        return paced(args, lambda p: d.batch_run(device_acceptance,p,folder), time.sleep)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
