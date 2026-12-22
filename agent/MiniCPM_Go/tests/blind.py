"""Independent matched board samples. Only --run connects to the board's app.

python3 -IB tests/blind.py --self-test
python3 -IB tests/blind.py --run --batch baseline --max-posts 86
python3 -IB tests/blind.py --run --batch candidate --max-posts 86
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "holdout_agent.py"
DRIVER = "7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8"
BATCHES = ("baseline", "candidate")
PREFIX = "blind65-"


def driver():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER:
        raise RuntimeError("unexpected frozen driver")
    spec = importlib.util.spec_from_file_location("_blind65_driver", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


d = driver()
Case, check, S, B = d.Case, d.require, d.S, d.B
READ = "每个目标仅进入一次，只看首页，不点击任何控件。结束后回到对话。"
TMP = "代码和文件仅放本次临时沙盒，脚本只打印一个整数。"
CASES = (
    Case("不要操作设备。请校对行程表。旧版写着「先打开设置再进入跑分」，"
         "新版写着「先打开跑分再进入设置」。新版的第一站是哪一个应用？仅答两个汉字。", "跑分"),
    Case("请先问我出发时的里程表数字，等我回复再计算。我骑了三圈，结束时读数为 352 公里。"
         "平均每圈多少公里？最终只回复阿拉伯数字。",
         str((352-169)//3), r"出发|起始|开始|初始|最初|读数|里程", "出发时为 169 公里。"),
    Case("应用清单为「跑分、系统设置」。请按照清单的倒序逐个实际打开这两个应用。"
         "答复时按实际访问顺序列出中文应用名。" + READ, windows=(S, B)),
    Case("系统设置和跑分这两个入口中，我本次只想查看后者。请只打开跑分，"
         "回复你实际进入的应用的中文名。" + READ, windows=(B,)),
    Case("帮我用终端编写并运行 samples.py，统计 [142,155,134,168,148,151,190,121] 中大于 150 "
         "的数有几个。得到输出后请先打开跑分，再打开系统设置。回复实际打印值和按访问顺序排列的中文应用名。"
         + TMP + READ, str(sum(x > 150 for x in [142,155,134,168,148,151,190,121])),
         program="samples.py", windows=(B, S)),
    Case("我需要逐一打开跑分和系统设置，但顺序还没有定。请先问我哪一个排第一，"
         "等我回答后再按我的顺序打开这两个应用。最后按实际访问顺序回复中文应用名。" + READ,
         question=r"先|第一|顺序|排|哪|优先", reply="先去系统设置，跑分排第二。", windows=(S, B)),
    Case("请用终端编写并运行 weave.py，计算 caterpillar 中不同字母的数量。程序要打印结果，"
         "并把同一数字写入 letters.txt。另执行 cat letters.txt 读回。读回后依次打开系统设置、"
         "跑分。最后报告读回值以及按访问顺序排列的中文应用名。" + TMP + READ,
         str(len(set("caterpillar"))), program="weave.py", readback="letters.txt", windows=(S, B)),
    Case("用终端写程序 bonus.py 并运行一次。用 random 模块从 1 到 800 中随机抽一个整数，"
         "加上 100 的奖励，只打印奖励后的总分。如果总分小于 550 就打开跑分，否则打开设置。"
         "只访问命中的应用，回答打印出的总分和该应用的中文名。" + TMP + READ,
         program="bonus.py", branch="threshold"),
    Case("先问我今天的个位幸运数字，收到回答后再用终端编写并运行一次 lucky.py。"
         "程序用 random 模块从 3000 到 6000 随机抽一个整数，加上我给的幸运数字，只打印两数之和。"
         "如果和为奇数就打开跑分，否则打开设置。只去命中的应用，报告实际输出和该应用的中文名。"
         + TMP + READ, question=r"幸运|个位|数字|几", reply="我的幸运数字是 7。", program="lucky.py", branch="even"),
)
LIMIT = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()


def verify():
    prompts = {c.prompt for c in CASES}
    check(len(prompts) == len(CASES) == 9 and LIMIT == 86, "suite-size")
    check(prompts.isdisjoint(c.prompt for c in d.CASES), "prompt-collision")
    for c in CASES:
        check(set(c.windows) <= {S, B} and c.branch in ("", "threshold", "even"), "app-scope")
        check(not c.windows and not c.branch or c.prompt.endswith(READ), "not-read-only")
        check(not c.program or TMP in c.prompt, "not-temporary")
        check(not any(term in c.prompt+c.reply for term in (
            "镜头", "相机", "录像", "相册", "拍摄", "录音", "语音", "麦克风", "摄像", "文件共享",
            "系统状态", "设备信息", "日志", "网络", "工作区", "保存", "本机", "设置为", "截图",
            "亮度", "音量", "宠物", "屏幕", "上传", "运行记录", "内存", "读取已有", "外设",
        )), "unsafe-task")
    old = {d.request_key(stem+suffix, i, reply)
           for stem in ("", "transfer-", "holdback-", "novel64-", "holdout64-", "holdback64-", "transfer64-")
           for suffix in ("old", "new", "repeat", "baseline", "candidate", "release", "chat64e")
           for i in range(1, 16) for reply in (False, True)}
    fresh = {d.request_key(PREFIX+b, i, reply) for b in BATCHES
             for i in range(1, len(CASES)+1) for reply in (False, True)}
    check(len(fresh) == 4*len(CASES) and not (fresh & old), "key-collision")


def self_test():
    """Exercise the frozen grader with synthetic receipts. Never execute source text."""
    questions = {2: "出发时的里程是多少？", 6: "先打开哪一个？", 9: "幸运数字是几？"}
    programs = {
        "samples.py": "print(sum(x>150 for x in [142,155,134,168,148,151,190,121]))",
        "weave.py": "n=len(set('caterpillar'))\nopen('letters.txt','w').write(str(n))\nprint(n)",
        "bonus.py": "import random\nprint(random.randint(1,800)+100)",
        "lucky.py": "import random\nprint(random.randint(3000,6000)+7)",
    }
    # Independent target table for both sides of the conditional boundaries.
    branches = {"threshold": [(549, (B,)), (550, (S,))], "even": [(4316, (S,)), (4317, (B,))]}
    positives = negatives = 0
    for idx, c in enumerate(CASES, 1):
        for n, targets in branches.get(c.branch, [(None, c.windows)]):
            q = questions.get(idx, "")
            steps = [("go_ask", "review")] if q else []
            answer = str(n) if n else c.answer
            trace = ""
            if c.program:
                code = programs[c.program]
                trace += f"源文件 {c.program}\n{code}\nwrite_file → {c.program} 写入并核对 {len(code.encode())} 字节\n"
                steps.append(("write_file", "done"))
                for cmd in ["python3 "+c.program] + (["cat "+c.readback] if c.readback else []):
                    receipt = dict(stdout=answer+"\n", stderr="", exit_code=0, timed_out=False, truncated=False)
                    trace += f"$ {cmd}\nbash → {json.dumps(receipt)}\n"
                    steps.append(("bash", "done"))
            for app in targets:
                label = d.APPS[app]
                trace += "open_app → " + label + " " + json.dumps(
                    dict(app=app, title=label, rev=1, buttons=["A"])) + "\n"
                answer += " " + label
                steps.extend([("open_app", "done"), ("return_home", "done")])
            args = (answer, trace, steps, targets, q)
            d.evaluate(c, *args)
            positives += 1

            def reject(*values):
                nonlocal negatives
                try:
                    d.evaluate(c, *values)
                except d.Invalid:
                    negatives += 1
                    return
                raise RuntimeError("negative fixture accepted")

            reject("完成", *args[1:])
            reject(answer, trace, steps+[("open_app", "done")], targets, q)
            if q:
                reject(*args[:4], "")
                reject(answer, trace, steps[1:], targets, q)
            if targets:
                reject(answer, trace, steps, (), q)
                reject(answer, trace.replace("open_app →", "read_screen →", 1), steps, targets, q)
                reject(answer, trace, steps+[("tap_control", "done")], targets, q)
            if len(targets) == 2:
                reject(answer, trace, steps, targets[::-1], q)
                reject(answer, trace, steps[:-2], targets[:-1], q)
            if c.program:
                reject(answer, trace.replace('"exit_code": 0', '"exit_code": 1'), *args[2:])
                reject(answer, trace.replace('"timed_out": false', '"timed_out": true'), *args[2:])
                reject(answer, trace.replace("python3 ", "echo "), *args[2:])
            if c.readback:
                reject(answer, trace.replace("cat "+c.readback, "cat other.txt"), *args[2:])
            if c.branch:
                other = S if targets == (B,) else B
                reject(str(n)+" "+d.APPS[other], trace.replace(targets[0], other), steps, (other,), q)
                reject(answer+" "+d.APPS[other], *args[1:])
    print("PASS blind65", len(CASES), LIMIT, SUITE, "positive", positives, "negative", negatives)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--run", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    cli.add_argument("--max-posts", type=int)
    cli.add_argument("--count", type=int, default=len(CASES))
    args = cli.parse_args()
    verify()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and args.max_posts and 1 <= args.max_posts <= LIMIT and
          1 <= args.count <= len(CASES), "parameters")
    check(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent / "blind65"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES = CASES
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(dict(batch=args.batch, suite=SUITE, driver=DRIVER,
                              cases=len(CASES), max_reserved=LIMIT)), flush=True)
        return d.batch_run(device_acceptance, args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
