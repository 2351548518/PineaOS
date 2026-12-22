"""Independent debugging pair, using the unchanged repair65 runner and grader.

python -IB tests/repair_transfer65.py --self-test
python3 -IB tests/repair_transfer65.py --paid
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().with_name("repair65.py")
DRIVER = "7638033d07ba3791c8012bed434062c5693ad6114629a301b3e838884c0fbd19"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != DRIVER:
    raise RuntimeError("unexpected repair driver")
spec = importlib.util.spec_from_file_location("_repair_transfer_driver", SOURCE)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
trial, grade = driver.trial, driver.grade

EXAMPLES = {
    "ends": ("readings = [14, 26, 35, 9]\nprint(readings[0] + readings[4])",
             "IndexError", "计算首项和末项之和。", "23"),
    "books": ("pages = [18, 12, 26]\nprint(sum(page))",
              "NameError", "计算三本绘本的总页数。", "56"),
}


def prompt(name):
    source, _, goal, _ = EXAMPLES[name]
    return (f"帮我调试程序 {name}.py，目标是{goal}仅在本次临时沙盒操作。"
            f"先把下方代码原样写入 {name}.py，不能提前修改。用终端执行 python3 {name}.py 复现异常。"
            f"根据实际报错修正同一文件，第一行输入保持原样。再用终端执行 python3 {name}.py 验证。"
            "程序只打印结果整数。禁止写死答案或编造结果。最后报告首次异常的英文类型名和修复后的实际输出。\n"
            + source)


assert set(driver.EXAMPLES).isdisjoint(EXAMPLES)
assert {x[1] for x in driver.EXAMPLES.values()}.isdisjoint(x[1] for x in EXAMPLES.values())
driver.EXAMPLES = EXAMPLES
driver.prompt = prompt
SUITE = hashlib.sha256(repr([(k, v, prompt(k)) for k, v in EXAMPLES.items()]).encode()).hexdigest()


def self_test():
    # Run only fixed fixture source strings locally, never generated code.
    import subprocess
    fixes = {"ends": "print(readings[0] + readings[-1])", "books": "print(sum(pages))"}
    steps = [("write_file","done"),("bash","nonzero"),("write_file","done"),("bash","done")]
    for name, (source, error, _, answer) in EXAMPLES.items():
        fixed = source.splitlines()[0] + "\n" + fixes[name]
        trace = ""
        for code in (source, fixed):
            run = subprocess.run([sys.executable, "-IB", "-c", code], capture_output=True,
                                 text=True, timeout=5, check=False)
            assert (run.returncode != 0 and error in run.stderr) if code == source else (
                run.returncode == 0 and not run.stderr and run.stdout.strip() == answer)
            fn = name + ".py"
            record = dict(exit_code=run.returncode, stdout=run.stdout, stderr=run.stderr,
                          timed_out=False, truncated=False)
            trace += (f"源文件 {fn}\n{code}\nwrite_file → {fn} 写入并核对 {len(code.encode())} 字节\n"
                      f"$ python3 {fn}\nbash → {json.dumps(record)}\n")
        response = error+" "+answer
        assert grade(name, response, trace, "done", steps) == "ok"
        assert grade(name, response, trace, "done", steps[2:]) == "missing-repair-sequence"
        assert grade(name, answer, trace, "done", steps) == "answer"
        assert grade(name, response, trace.replace("$ python3", "$ echo"), "done", steps) == "command"
        assert grade(name, response, trace.replace(error, "Other"), "done", steps) == "execution"
        assert grade(name, response, trace.replace('"truncated": false', '"truncated": true'),
                     "done", steps) == "incomplete"
        assert grade(name, response, trace.replace(fixed, fixed.replace("[1", "[2")),
                     "done", steps) == "changed-input"
    print("PASS repair_transfer65 2 positive 12 negative", SUITE)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"] and __debug__:
        self_test()
    elif sys.argv[1:] == ["--paid"] and sys.flags.isolated and __debug__ and hasattr(os, "getuid") and os.getuid() == 0:
        os.umask(0o077)
        trial()
    else:
        raise SystemExit("requires --self-test or isolated --paid on paired test board")
