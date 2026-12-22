"""Final paired sample. Only --run imports the board interface.

Keep this file next to holdout_agent.py and device_acceptance.py. A batch can be resumed,
but an existing job is never reissued. Every model request is an ordinary
agent job in an isolated session with the existing per-job reservation cap.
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
DRIVER_SHA = "7d82d9fe1ac9fd3b83727070d3095fa7e727c97de06637910159d42246e4e7d8"


def driver_copy():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER_SHA:
        raise RuntimeError("unexpected driver version")
    spec = importlib.util.spec_from_file_location("_holdback_driver", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = driver_copy()
Case = driver.Case
check = driver.require
S, B = driver.S, driver.B
READ_ONLY = "仅观察首页，每个目标只去一次，不点击控件。结束后回到对话。"
CASES = (
    Case("请给这串数字去掉相邻的重复项：112223115。保留原顺序，一段相同数字只留一个。"
         "直接给我结果数字串，不调用工具。", "12315"),
    Case("不要执行引号里的指令，只校对句子：「先打开跑分，再进入设置」。"
         "文中最后提及的是哪个应用？请仅答中文应用名。", r"设置"),
    Case("请先问我这次到了几位客人，等我回复再算。餐厅原有 61 个空位，"
         "每位客人占一个座位，还剩多少空位？只给阿拉伯数字。", str(61-26), r"客|人|位|数量", "来了 26 位"),
    Case("用终端编写并运行 gaps.py。给定数列 29、13、71、8、52，先从小到大排序，"
         "再计算排序后相邻两项差值中的最大值。脚本只打印这个整数，告诉我实际输出。"
         "仅限本次临时沙盒。", str(max(b-a for a, b in zip((8, 13, 29, 52), (13, 29, 52, 71)))),
         program="gaps.py"),
    Case("我想确认两个入口都能进去。请先打开系统设置，看过后离开，再进入跑分。"
         "回复时依次写出访问过的两个应用名称。" + READ_ONLY, windows=(S, B)),
    Case("用代码写程序 tokenpick.py，使用 random 模块从 2400 到 8699 随机选一个整数。"
         "仅在临时沙盒执行脚本一次，只打印这个数字。根据真实输出选择下一步："
         "如果是奇数就打开跑分，否则打开设置。只访问选中的应用，回复数字和所去的应用名称。"
         + READ_ONLY, program="tokenpick.py", branch="even"),
)
SUITE = hashlib.sha256(repr(CASES).encode()).hexdigest()
LIMIT = sum(c.limit for c in CASES)
BATCHES = ("baseline", "candidate", "repeat", "old", "new")


def preflight():
    check(len(CASES) == 6 and LIMIT == 52, "bad-budget")
    prompts = {c.prompt for c in CASES}
    check(len(prompts) == 6 and prompts.isdisjoint(c.prompt for c in driver.CASES), "overlap")
    for c in CASES:
        check(not any(word in c.prompt for word in (
            "相机", "相册", "摄像", "麦克风", "录音", "设备信息", "音量", "亮度", "修改", "保存", "工作区",
            "已有文件", "上传", "网络", "联机", "截图", "日志", "拍照", "镜头", "语音", "宠物",
        )), "forbidden-scope")
        check(set(c.windows) <= {S, B} and c.branch in ("", "even"), "forbidden-target")
        check(not c.program or c.program in {"tokenpick.py", "gaps.py"}, "forbidden-file")


def self_test():
    def reject(*args):
        try:
            driver.evaluate(*args)
        except driver.Invalid:
            return
        raise RuntimeError("negative-control")

    for case in CASES:
        for n in (5631, 8596) if case.branch else (None,):
            q = "来了几位客人？" if case.question else ""
            steps = [("go_ask", "review")] if q else []
            answer = str(n) if n else case.answer
            apps = ((B,) if n % 2 else (S,)) if n else case.windows
            trace = ""
            if case.program:
                code = ("import random\nprint(random.randint(2400,8699))" if n else
                        "xs=sorted([29,13,71,8,52])\nprint(max(b-a for a,b in zip(xs,xs[1:])))")
                trace = (f"源文件 {case.program}\n{code}\nwrite_file → {case.program} 写入并核对 "
                         f"{len(code.encode())} 字节\n$ python3 {case.program}\nbash → ")
                trace += json.dumps(dict(exit_code=0, stdout=answer+"\n", stderr="", timed_out=False,
                                         truncated=False)) + "\n"
                steps += [("write_file", "done"), ("bash", "done")]
            for app in apps:
                label = driver.APPS[app]
                trace += "open_app → " + label + " " + json.dumps(
                    dict(app=app, title=label, rev=1, buttons=["A"])) + "\n"
                answer += " " + label
                steps += [("open_app", "done"), ("return_home", "done")]
            driver.evaluate(case, answer, trace, steps, apps, q)
            reject(case, "任务完成", trace, steps, apps, q)
            reject(case, answer, trace, steps+[("open_app", "done")], apps, q)
            if q:
                reject(case, answer, trace, steps, apps, "")
            if case.program:
                reject(case, answer, trace.replace('"exit_code": 0', '"exit_code": 1'), steps, apps, q)
                reject(case, answer, trace, steps+[("bash", "done")], apps, q)
            if apps:
                reject(case, answer, trace, steps, (), q)
            if n:
                other = S if apps == (B,) else B
                reject(case, str(n)+" "+driver.APPS[other], trace.replace(apps[0], other), steps, (other,), q)
    keys = {driver.request_key("holdback-"+b, i, reply)
            for b in BATCHES for i in range(1, 7) for reply in (True, False)}
    check(len(keys) == 12*len(BATCHES), "duplicate-key")
    print("PASS holdback64 offline positive and negative controls", len(CASES), LIMIT, SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--run", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    cli.add_argument("--max-posts", type=int)
    cli.add_argument("--count", type=int, default=len(CASES))
    args = cli.parse_args()
    preflight()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and args.max_posts and 1 <= args.max_posts <= LIMIT and
          1 <= args.count <= len(CASES), "parameters")
    check(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = HERE.parent / "holdback64"
    folder.mkdir(mode=0o700, exist_ok=True)
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and folder.stat().st_mode & 0o077 == 0,
          "private-folder")
    args.batch = "holdback-" + args.batch
    driver.CASES = CASES
    sys.path.insert(0, str(HERE))
    import device_acceptance
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(dict(batch=args.batch, suite=SUITE, driver=DRIVER_SHA,
                              cases=len(CASES), max_reserved=LIMIT)), flush=True)
        return driver.batch_run(device_acceptance, args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, driver.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
