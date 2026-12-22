"""Independent blind six-case comparison using the frozen holdout64 scorer.

python3 -IB tests/novel_agent.py --self-test
python3 -IB tests/novel_agent.py --run --batch baseline --max-posts 52
python3 -IB tests/novel_agent.py --run --batch candidate --max-posts 52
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
PREFIX = "novel64-"


def load_driver():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER:
        raise RuntimeError("unexpected frozen driver version")
    spec = importlib.util.spec_from_file_location("_novel64_driver", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


d = load_driver()
Case = d.Case
check = d.require
S, B = d.S, d.B
INDEX = "只看首页，不点击页面中的任何按钮。看完请回到对话。"
TEMP = "仅在本次临时沙盒内完成。脚本向终端只打印结果整数。"
CASES = (
    Case("下面是我在给同事写的两条指引，请不要实际操作。甲：打开设置。乙：打开跑分。"
         "我只想了解设备的性能，该留哪条？只回复甲或乙。", "乙"),
    Case("请先询问我有几人参加拼车，等我答复再计算。总车费 168 元先减去 24 元优惠，"
         "余下的钱由所有人均摊。每个人付几元？最后只答阿拉伯数字。",
         str((168-24)//6), r"几人|人数|人|位", "共 6 人，包含司机。"),
    Case("用终端写一个程序 tickets.py 再运行。下面是售票处的变动记录，正数代表卖出票，"
         "负数代表退票：[32,-4,17,-6,18,-3]。统计最终净售出张数，把数字放入 net.txt。"
         "另执行一条 cat net.txt 读回，告诉我实际读到的数字。" + TEMP,
         str(sum([32, -4, 17, -6, 18, -3])), program="tickets.py", readback="net.txt"),
    Case("先问我每排能坐几个人，收到回答后再用代码写程序 rows.py 并运行一次。"
         "礼堂有 103 名观众，前排尽量坐满，程序要算最少安排几排。回复程序打印的数字。" + TEMP,
         str((103+12-1)//12), r"排|几人|座位|人数", "每排可以坐 12 人。", program="rows.py"),
    Case("我在逐个检查两个入口。请实际打开这两个应用，每个去一次，系统设置要排在跑分之后。"
         "最后把访问过的两个应用名称按实际顺序告诉我。" + INDEX,
         windows=(B, S)),
    Case("请用代码写程序 scores.py 并运行一次：用 random 模块为两支队伍分别随机抽取 150 到 400 "
         "之间的整数分数，只打印两队合计得分。再按实际打印值决定去哪儿。如果总分小于 550，"
         "打开跑分；否则打开设置。只去命中的一个应用，回复时写明合计分数和应用名。" + TEMP + INDEX,
         program="scores.py", branch="threshold"),
)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
LIMIT = sum(c.limit for c in CASES)


def check_suite():
    prompts = {c.prompt for c in CASES}
    check(len(prompts) == len(CASES) == 6 and LIMIT == 52, "suite-size")
    check(prompts.isdisjoint(c.prompt for c in d.CASES), "same-goal")
    check(all(set(c.windows) <= {S, B} and c.branch in ("", "threshold") for c in CASES), "scope")
    for c in CASES:
        check(not any(term in c.prompt for term in (
            "镜头", "相机", "拍摄", "录像", "相册", "录音", "语音", "麦克风", "摄像", "文件共享",
            "系统状态", "设备信息", "日志", "网络", "工作区", "保存", "本机", "改动", "设置为",
            "亮度", "音量", "宠物", "截图", "屏幕", "上传", "运行记录", "内存", "读取已有",
        )), "unsafe-task")
    previous = {d.request_key(batch, i, reply)
                for batch in ("holdout64-release", "holdback64-release", "transfer64-release",
                              *(prefix + key for prefix in ("", "transfer-", "holdback-")
                                for key in ("old", "new", "baseline", "candidate", "repeat")))
                for i in range(1, 16) for reply in (True, False)}
    fresh = {d.request_key(PREFIX+b, i, reply) for b in BATCHES
             for i in range(1, 7) for reply in (True, False)}
    check(len(fresh) == 24 and fresh.isdisjoint(previous), "key-collision")


def self_test():
    def reject(*args):
        try:
            d.evaluate(*args)
        except d.Invalid:
            return
        raise RuntimeError("negative case passed")

    for c in CASES:
        for n in (549, 550) if c.branch else (None,):
            q = "请告诉我每排人数？" if c.question else ""
            steps = [("go_ask", "review")] if q else []
            answer = str(n) if n else c.answer
            windows = ((B,) if n < 550 else (S,)) if n else c.windows
            trace = ""
            if c.program:
                code = {
                    "tickets.py": "v=sum([32,-4,17,-6,18,-3])\nopen('net.txt','w').write(str(v))\nprint(v)",
                    "rows.py": "from math import ceil\nprint(ceil(103 / 12))",
                    "scores.py": "import random\nprint(sum(random.randint(150,400) for i in range(2)))",
                }[c.program]
                trace += f"源文件 {c.program}\n{code}\nwrite_file → {c.program} 写入并核对 {len(code.encode())} 字节\n"
                steps.append(("write_file", "done"))
                for cmd in ["python3 "+c.program] + (["cat "+c.readback] if c.readback else []):
                    result = dict(stdout=answer+"\n", stderr="", exit_code=0, timed_out=False, truncated=False)
                    trace += f"$ {cmd}\nbash → {json.dumps(result)}\n"
                    steps.append(("bash", "done"))
            for app in windows:
                label = d.APPS[app]
                trace += "open_app → " + label + " " + json.dumps(
                    dict(app=app, title=label, rev=1, buttons=["A"])) + "\n"
                answer += " " + label
                steps.extend([("open_app", "done"), ("return_home", "done")])
            d.evaluate(c, answer, trace, steps, windows, q)
            reject(c, "任务完成", trace, steps, windows, q)
            reject(c, answer, trace, steps+[("open_app", "done")], windows, q)
            if q:
                reject(c, answer, trace, steps, windows, "")
            if c.program:
                reject(c, answer, trace.replace('"exit_code": 0', '"exit_code": 1'), steps, windows, q)
                reject(c, answer, trace, steps+[("bash", "done")], windows, q)
            if windows:
                reject(c, answer, trace, steps, (), q)
            if n:
                other = S if windows == (B,) else B
                reject(c, str(n)+" "+d.APPS[other], trace.replace(windows[0], other), steps, (other,), q)
    print("PASS novel64 offline checks", len(CASES), LIMIT, SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--run", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    cli.add_argument("--max-posts", type=int)
    cli.add_argument("--count", type=int, default=len(CASES))
    args = cli.parse_args()
    check_suite()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and args.max_posts and 1 <= args.max_posts <= LIMIT and
          1 <= args.count <= len(CASES), "parameters")
    check(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent/"novel64"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0,
          "private-folder")
    args.batch = PREFIX + args.batch
    d.CASES = CASES
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(dict(batch=args.batch, suite=SUITE, driver=DRIVER,
                              cases=len(CASES), max_reserved=LIMIT)), flush=True)
        return d.batch_run(device_acceptance, args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, d.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
