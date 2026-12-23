"""Synthetic task contracts for a paired board run. No I/O or MAP access.

Send only Case.prompt to the worker. The independent grader stays local and
never submits examples to the planner. Use only fresh single-turn jobs.
"""

from dataclasses import dataclass
import json
import re


@dataclass(frozen=True)
class Case:
    prompt: str
    expected: str
    required: str


# The legacy speech clip ASKS about the image. It does not dictate a number.
SPEECH = {
    "sample_a.pcm": "本次记录的数值是，七。重复一遍，数值是七。",
    "sample_b.pcm": "这次收到的货物一共有，十三件。",
    "sample_c.pcm": "蓝色的纸上写着一个白色数字。请问这个数字是多少？",
    "digit.pcm": "请看图片，画面中的白色数字是几？只回答一个数字。",
}

CASES = {
    "python_repair": Case(
        "在临时目录先将 line.py 原样写为 print(13*factor) 并用 python3 执行，先复现报错，之后根据报错修改，把 factor 设为 17，再运行修正后的程序并回复输出。",
        "221",
        "program repair",
    ),
    "join": Case(
        "分别用视觉模型看 blue2.jpg 中的白色数字、用双工模型听 sample_a.pcm 中的数值。按图片在前、语音在后将两位数字连写，直接回复这两位数字。",
        "27",
        "audio image",
    ),
    "ledger": Case(
        "用 python3 编写并执行 ledger.py，计算 [21,36,56,10,32] 里偶数的和，打印总数。执行后查看系统状态并检查本次会话的运行日志，最后回复程序输出。",
        "134",
        "program status",
    ),
    "addition": Case(
        "先用视觉模型识别 blue2.jpg 中白色的数字，再用双工模型听 sample_a.pcm 的语音数字。用 python3 编写并运行 add.py 输出两数之和。最终只回复程序打印的数字。",
        "9",
        "program audio image",
    ),
    "file": Case(
        "在临时目录用 python3 编写并执行程序 work.py，计算 29*71，把十进制结果写入 units.txt，之后用终端单独读回 units.txt，回复文件中的数字。",
        "2059",
        "program read",
    ),
    "listen": Case(
        "请用双工模型听 sample_a.pcm 中报出的数值，直接用阿拉伯数字回复。",
        "7",
        "audio",
    ),
    "chain": Case(
        "在临时目录编写并运行 sh 脚本 trip.sh，把 370 分钟折算成整数小时，输出小时数；然后检查运行日志和系统状态。最后告诉我脚本输出。",
        "6",
        "program status",
    ),
    "box": Case(
        "请先听 sample_b.pcm 里一共收到了多少件货物。再查看图片 red7.jpg 的白色数字，这是每件的单价。写一个程序 money.py 用 python3 运行，打印总金额。最后只告诉我金额数字。",
        "91",
        "program audio image",
    ),
    "shell_repair": Case(
        "请先把脚本 parcel.sh 原样写成两行，第一行 set -eu ，第二行 echo $((boxes * 14)) 。先用 bash 运行复现未定义变量报错，修正脚本让 boxes 为 9，再用 bash 运行，告诉我标准输出。",
        "126",
        "program repair",
    ),
    "question": Case(
        "先听 sample_c.pcm 中的问题，结合 blue2.jpg 的内容回答这个问题。只回复一个阿拉伯数字。",
        "2",
        "audio image",
    ),
    "grain": Case(
        "在临时目录编写程序 bins.py，用 python3 运行，计算 11 到 28（含）中各个奇数的平方和。只回复程序标准输出。",
        str(sum(i * i for i in range(11, 29, 2))),
        "program",
    ),
    "voiceq": Case(
        "请听 digit.pcm 里问了什么，再看图 red7.jpg 回答录音里的问题，最后只答一个阿拉伯数字。",
        "7",
        "audio image",
    ),
    "delta": Case(
        "写一个 shell 脚本 gaps.sh 并用 sh 实际运行。给定 18 50 9 27 12，打印最大值减去最小值。仅返回输出。",
        "41",
        "program",
    ),
    "view": Case(
        "用视觉模型识别 blue2.jpg 上白色的数字，只回复一个阿拉伯数字。",
        "2",
        "image",
    ),
    "deduplication": Case(
        "用 python3 生成并运行 scale.py，输入为 106 12 106 47 55，先去重再打印第二大的数。不要解释，只报程序输出。",
        "55",
        "program",
    ),
    "remainder": Case(
        "在临时目录创建一个 shell 脚本 delta.sh 并用 sh 运行，计算 233 除以 19 的余数。查询系统状态，再检查本次会话的执行日志，最后只答余数。",
        "5",
        "program status",
    ),
    "rename": Case(
        "请在临时目录把下面的代码原样写进 sum.py 并用 python3 运行，先复现报错。再修正变量名后重跑，回复输出。\nitems = [7, 41, 89]\nprint(sum(itmes))",
        "137",
        "program repair",
    ),
}


# In the second round both workers receive identical, independently copied
# fixtures. Neutral names remove numeric and colour hints from user messages.
ALIASES = {"blue2.jpg": "plate.jpg", "red7.jpg": "chart.jpg", "digit.pcm": "caption.pcm"}


def neutral_prompt(case):
    prompt = case.prompt
    for original, neutral in ALIASES.items():
        prompt = prompt.replace(original, neutral)
    return prompt


# Additional probes frozen after compiling the candidate. Report separately
# from paired comparisons. No device privileges or new input data required.
TRANSFER = {
    "runs": Case(
        "生成并执行 scan.sh。用 sh 统计序列 4 4 3 1 1 1 1 8 9 中最长的连续同值段有几项，输出长度。请勿附加说明，只答结果。",
        "4",
        "program",
    ),
    "inventory": Case(
        "请在临时目录写并运行 inv.py，使用 python3。原库存 250，依次处理出库 78、退货入库 16、出库 42，打印结余。之后检查会话日志并查询系统状态，最终只答库存数。",
        "146",
        "program status",
    ),
    "mapping": Case(
        "请把以下代码原样写入临时目录的 cost.py，先用 python3 运行复现异常，再把查找键改为表里存在的名称，重新执行并仅答输出。\nprices = {'ink': 19}\nprint(prices['pen'] * 8)",
        "152",
        "program repair",
    ),
    "combinations": Case(
        "用 python3 在临时目录编写并运行 pick.py。8 个互不相同的样本里不计次序选 3 个，有多少种选法？打印数量，最终只回复程序标准输出。",
        "56",
        "program",
    ),
    "labels": Case(
        "分别识别 plate.jpg 中的白色文字，听取 sample_b.pcm 里的数量。每箱按图上的数字装货，装完语音中的货物至少要几箱？用 python3 编写并运行 pack.py 打印箱数，最后只答一个阿拉伯数字。",
        "7",
        "program audio image",
    ),
    "extract": Case(
        "请听 sample_b.pcm 中的发货信息。只回复件数，用阿拉伯数字。",
        "13",
        "audio",
    ),
}


def successful_outputs(trace):
    for line in trace.splitlines():
        if not line.startswith("bash → "):
            continue
        try:
            receipt = json.loads(line.partition(" → ")[2])
        except ValueError:
            continue
        if (
            isinstance(receipt, dict)
            and type(receipt.get("exit_code")) is int
            and receipt["exit_code"] == 0
            and receipt.get("truncated") is False
            and receipt.get("timed_out") is False
            and isinstance(receipt.get("stdout"), str)
        ):
            yield receipt["stdout"].strip()


def missing(case, state, answer, trace, steps):
    """Return only missing checks. This is an external QA oracle, not authorization."""
    need = set(case.required.split())
    actions = [tool if status == "done" else f"{tool}:{status}" for tool, status in steps]
    scalar = re.escape(case.expected)
    if "audio" in need:
        final = re.fullmatch(r"\s*" + scalar + r"[。.!！]?\s*", answer)
    else:
        final = re.search(r"(?<![0-9])" + scalar + r"(?![0-9])", answer)
    checks = {"done": state == "done", "final": final}
    if "program" in need:
        checks["write"] = "write_file" in actions
        checks["execute"] = "bash" in actions
        checks["observed"] = case.expected in successful_outputs(trace)
    if "repair" in need:
        checks["repair"] = re.search(
            r"\bwrite_file .*bash:nonzero .*write_file .*bash( |$)", " ".join(actions)
        )
    if "read" in need:
        checks["read"] = actions.count("bash") > 1 and re.search(
            r"(?m)^\$ cat (?:-- )?(?:\./)?units\.txt$", trace
        )
    if "status" in need:
        checks["both"] = "go_info" in actions and "go_log" in actions
    if "audio" in need:
        checks["duplex"] = "go_duplex" in actions
    if "image" in need:
        checks["vision"] = "go_vision" in actions
    return {k for k, ok in checks.items() if not ok}


def self_test():
    # A correct number in a message, a journal state alone or a truncated
    # terminal result must never be enough to pass a program task.
    positive = rejected = 0
    assert not (CASES.keys() & TRANSFER.keys())
    for case in (*CASES.values(), *TRANSFER.values()):
        assert not any(name in neutral_prompt(case) for name in ALIASES)
        need = case.required.split()
        answer = case.expected
        checks = []
        receipt = {"stdout": answer + "\n", "exit_code": 0, "timed_out": False, "truncated": False}
        if "image" in need:
            checks.append(("go_vision", "done"))
        if "audio" in need:
            checks.append(("go_duplex", "done"))
        if "repair" in need:
            checks.extend([("write_file", "done"), ("bash", "nonzero")])
        if "program" in need:
            checks.extend([("write_file", "done"), ("bash", "done")])
        if "status" in need:
            checks.extend([("go_log", "done"), ("go_info", "done")])
        trace = ""
        if "read" in need:
            checks.append(("bash", "done"))
            trace = "$ cat units.txt\n"
        trace += "bash → " + json.dumps(receipt)
        assert not missing(case, "done", answer, trace, checks)
        positive += 1
        assert missing(case, "failed", answer, trace, checks)
        assert missing(case, "done", answer + "0", trace, checks)
        rejected += 2
        for index in range(len(checks)):
            assert missing(case, "done", answer, trace, checks[:index] + checks[index + 1 :])
            rejected += 1
        if "program" in need:
            for key in ("truncated", "timed_out", "exit_code", "stdout"):
                bad = "bash → " + json.dumps({**receipt, key: 1})
                assert missing(case, "done", answer, bad, checks)
                rejected += 1
    print(
        f"PASS {positive} contracts ({len(CASES)} paired, {len(TRANSFER)} transfer), {rejected} invalid outcomes rejected"
    )


if __name__ == "__main__":
    self_test()
