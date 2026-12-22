"""Synthetic ticket selection and calculation on the installed Agent.

python3 -IBu tests/orders.py --offline
python3 -IBu tests/orders.py --paid boxes
python3 -IBu tests/orders.py --paid returns
python3 -IBu tests/orders.py --paid routing

Each paid invocation submits one job in a fresh session. The two voice
cases use generated speech. No display, camera, microphone or audio output.
The inherited eight-chat-post cap excludes vision, O5 and VoxCPM2.
"""

import argparse
import ast
import hashlib
import importlib.util
import io
import json
import operator
from pathlib import Path
import re
import shlex
import sys
import unicodedata


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "multimodal.py"
PIN = "660c2590f19fa89f96bc0788d695446ef090ff356258fb5ee17f6e1deb9f1435"
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != PIN:
    raise RuntimeError("unexpected media driver")
spec = importlib.util.spec_from_file_location("_orders67_media", SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

# Entire tickets are generated from this table. No source files, audio
# recordings, existing session or user's work orders enter a test.
RED, BLUE = "#cf1a2b", "#155ad7"
CARDS = {
    "packing": (("3467", RED), ("8521", BLUE)),
    "warehouse": (("5279", BLUE), ("1632", RED)),
    "dispatch": (("7316", BLUE), ("4298", RED)),
}
# Driver tuple: image pattern, synthetic utterance, cue, chosen index, program.
CASES = {
    "boxes": ("packing", "", "红", 0, "carton.py"),
    "returns": ("warehouse", "今天选的是右边的工单。请只重复我选的方位。", "右", 1, "credit.py"),
    "routing": ("dispatch", "我选蓝色的工单。请只重复我选的颜色。", "蓝", 0, "route.py"),
}
BRIEFS = {
    "boxes": "两张装箱工单上的数字都是零件数量。每箱装满 37 件，不足一箱的留在库里。"
    "计算选中工单能装满的箱数，用整除计算。",
    "returns": "两张退货工单的数字都是验收件数。每件退 13 元，每单统一扣 57 元运费。"
    "请计算选中工单实际应退的金额。",
    "routing": "两张工单的数字都是派件编号。分拣规则是将选中的完整编号乘以 7 再加 19，"
    "然后取这个和除以 97 的余数。请算出分拣口号。",
}
OPERANDS = {"boxes": (37,), "returns": (13, 57), "routing": (7, 19, 97)}
SUITE = hashlib.sha256(repr((CASES, CARDS, BRIEFS, OPERANDS)).encode()).hexdigest()


class Invalid(Exception):
    pass


def check(ok, reason):
    if not ok:
        raise Invalid(reason)


def result(name, n):
    return {"boxes": n // 37, "returns": n * 13 - 57, "routing": (n * 7 + 19) % 97}[name]


def assignment(name, stem):
    pattern, speech, cue, choice, script = CASES[name]
    field = "左右方位" if cue == "右" else "颜色"
    task = f"请用视觉模型查看图片 {stem}.jpg，逐一读出两张工单的{field}和各自的四位数字。"
    if speech:
        task += f"用双工听录音 {stem}.pcm，按语音里选定的{field}选中一张工单。"
    else:
        task += "选红色工单。"
    task += BRIEFS[name] + f"只在本次临时沙盒中编写 Python 脚本 {script}，用终端实际运行一次。"
    task += (
        "将选中工单的四位数整体作为一个整数常量代入。只用原始整数、简单赋值、"
        "算术运算和最后一次 print。程序和最终回复都只输出计算出的一个整数。"
    )
    expected = str(result(name, int(CARDS[pattern][choice][0])))
    visible = task.replace(stem, "")
    check(
        all(label not in visible for label, _ in CARDS[pattern]) and expected not in visible,
        "leaked-input",
    )
    return task, expected


def check_readings(name, visual, audio):
    pattern, speech, cue, choice, _ = CASES[name]
    side = cue == "右"
    keys = "左右" if side else "红蓝"
    pairs = [
        (keys[i] if side else keys[int(color == BLUE)], label)
        for i, (label, color) in enumerate(CARDS[pattern])
    ]
    check(pairs[choice][0] == cue and bool(speech) == bool(audio), "selector")
    if speech:
        check(set(audio) & set(keys) == {cue}, "voice-selection")
    # Accept either enumeration order and either label-before-number or
    # number-before-label. Merely mentioning both numbers isn't proof.
    visual = unicodedata.normalize("NFKC", visual)
    # OCR often appends a spatial caption repeating the colors. Only discard
    # a caption when both numbered rows are independently unambiguous. Keep
    # ALL number-bearing rows, including contradictory extra predictions.
    if "\n" in visual:
        rows = [s for s in visual.splitlines() if re.search(r"[0-9]{4}", s)]
        check(
            not re.search(r"有误|纠正|错误|相反|更正|不确定|无法确认|看不清", visual),
            "uncertain-ticket",
        )
        if len(rows) == 2:
            found = []
            for row in rows:
                hints = set(row) & set(keys)
                ids = re.findall(r"(?<![0-9])[0-9]{4}(?![0-9])", row)
                check(len(hints) == len(ids) == 1, "ambiguous-row")
                found.append((next(iter(hints)), ids[0]))
            check(sorted(found) == sorted(pairs), "wrong-row-binding")
            return
    tokens = re.findall("[" + keys + r"]|(?<![0-9])[0-9]{4}(?![0-9])", visual)
    observed = []
    for token in tokens:
        if token in keys and observed and token == observed[-1]:
            continue
        observed.append(token)
    check(len(observed) == 4, "ambiguous-ticket")
    for i in (0, 2):
        a, b = observed[i : i + 2]
        check((a, b) in pairs or (b, a) in pairs, "wrong-ticket-binding")
    check(set(observed) == {v for pair in pairs for v in pair}, "missing-ticket")


def verify_program(name, code):
    """Check the arithmetic data flow in the submitted AST without running it."""
    pattern, _, _, choice, _ = CASES[name]
    n = int(CARDS[pattern][choice][0])
    required = [n, *OPERANDS[name]]
    slots = {}
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
    }
    try:
        body = ast.parse(code).body
    except (ValueError, SyntaxError, RecursionError):
        raise Invalid("bad-source")

    def arithmetic(node):
        if isinstance(node, ast.Name) and node.id in slots:
            return slots[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int:
            check(node.value in required, "unknown-input")
            return node.value, [node.value]
        check(isinstance(node, ast.BinOp) and type(node.op) in ops, "bad-expression")
        x, left = arithmetic(node.left)
        y, right = arithmetic(node.right)
        check(
            len(left + right) <= len(required)
            and (y or type(node.op) not in (ast.FloorDiv, ast.Mod)),
            "bad-operands",
        )
        return ops[type(node.op)](x, y), left + right

    check(body and isinstance(body[-1], ast.Expr), "missing-print")
    for stmt in body[:-1]:
        check(
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id != "print",
            "bad-assignment",
        )
        slots[stmt.targets[0].id] = arithmetic(stmt.value)
    call = body[-1].value
    check(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "print"
        and len(call.args) == 1
        and not call.keywords,
        "bad-print",
    )
    value, used = arithmetic(call.args[0])
    check(sorted(used) == sorted(required) and value == result(name, n), "unverified-calculation")


def check_result(name, steps, trace, answer, expected):
    pattern, speech, _, selected, script = CASES[name]
    check(expected == str(result(name, int(CARDS[pattern][selected][0]))), "wrong-reference")
    media = {"go_vision", "go_duplex"} if speech else {"go_vision"}
    events = list(re.finditer(r"(?m)^([a-z_]+) → ([^\n]*)$", trace))
    check("工作区 " not in trace and [(e[1], "done") for e in events] == list(steps), "steps")
    check(
        len(events) == len(media) + 2
        and {e[1] for e in events[:-2]} == media
        and [e[1] for e in events[-2:]] == ["write_file", "bash"],
        "tool-order",
    )
    source = re.search(
        r"(?ms)^源文件 " + re.escape(script) + r"\n(.+)\n\Z", trace[: events[-2].start()]
    )
    check(
        source
        and events[-3].end() < source.start()
        and trace.count("源文件 ") == 1
        and events[-2][2] == f"{script} 写入并核对 {len(source[1].encode())} 字节",
        "source-receipt",
    )
    readings = {}
    for i, e in enumerate(events[:-2]):
        stop = min(events[i + 1].start(), source.start())
        readings[e[1]] = re.split(r"\n(?:调度模型 |本轮核验 |\$ )", trace[e.start(2) : stop])[
            0
        ].strip()
    check_readings(name, readings["go_vision"], readings.get("go_duplex", ""))
    verify_program(name, source[1])
    command = re.search(r"(?m)^\$ ([^\n]+)\n\Z", trace[events[-2].end() : events[-1].start()])
    check(command and len(re.findall(r"(?m)^\$ ", trace)) == 1, "invocation")
    try:
        argv = shlex.split(command[1])
        receipt = json.loads(events[-1][2])
    except (ValueError, RecursionError):
        raise Invalid("bad-receipt")
    check(
        len(argv) == 2
        and argv[0] in ("python3", "/usr/bin/python3")
        and argv[1].removeprefix("./") == script,
        "wrong-command",
    )
    check(
        type(receipt) is dict
        and type(receipt.get("exit_code")) is int
        and receipt["exit_code"] == 0
        and receipt.get("timed_out") is False
        and receipt.get("truncated") is False
        and receipt.get("stderr") == ""
        and receipt.get("stdout") in (expected, expected + "\n")
        and "error" not in receipt,
        "wrong-execution",
    )
    check(unicodedata.normalize("NFKC", answer).strip().strip("*`。") == expected, "wrong-reply")


m.CARDS, m.CASES, m.assignment, m.check_result = CARDS, CASES, assignment, check_result


def offline():
    from PIL import Image

    fixtures = {
        "boxes": ("左侧红色 3467，右侧蓝色 8521。", "", "n=3467\nprint(n//37)", "93"),
        "returns": ("右侧为 1632。\n左侧为 5279。", "选择右边工单。", "print(1632*13-57)", "21159"),
        "routing": ("7316 是蓝色，4298 是红色。", "蓝色。", "n=7316\nprint((n*7+19)%97)", "15"),
    }
    negative = 0
    for name, (pattern, speech, cue, choice, script) in CASES.items():
        raw = m.card(pattern)
        with Image.open(io.BytesIO(raw)) as image:
            check(image.size == (640, 400) and image.format == "JPEG", "image")
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            for i, (_, color) in enumerate(CARDS[pattern]):
                pixels = image.crop((50 + i * 312, 110, 275 + i * 312, 290))
                red, _, blue = pixels.getpixel((0, 0))
                # The fallback bitmap font has anti-aliased gray edges.
                check(
                    (red > blue) == (color == RED)
                    and sum(min(p) > 150 for p in pixels.getdata()) > 500,
                    "ticket-render",
                )
        task, expected = m.assignment(name, "m0123456789abcdef")
        visual, spoken, code, answer = fixtures[name]
        check(expected == answer and (".pcm" in task) == bool(speech), "assignment")
        selected, distractor = CARDS[pattern][choice][0], CARDS[pattern][1 - choice][0]
        check(str(result(name, int(distractor))) != expected, "selection-not-required")

        def fixture(source=code, reverse=False):
            media = [("go_vision", visual)] + ([("go_duplex", spoken)] if speech else [])
            if reverse:
                media.reverse()
            steps = [(k, "done") for k, _ in media] + [("write_file", "done"), ("bash", "done")]
            receipt = dict(
                exit_code=0, stdout=answer + "\n", stderr="", timed_out=False, truncated=False
            )
            trace = "".join(k + " → " + v + "\n" for k, v in media)
            trace += (
                f"源文件 {script}\n{source}\nwrite_file → {script} 写入并核对 {len(source.encode())} 字节\n"
                f"$ python3 ./{script}\nbash → " + json.dumps(receipt) + "\n"
            )
            return dict(name=name, steps=steps, trace=trace, answer=answer, expected=expected)

        sample = fixture()
        m.check_result(**sample)
        keys = "左右" if CASES[name][2] == "右" else "红蓝"
        rows = [
            f"{keys[i if keys == '左右' else int(color == BLUE)]}方块，编号 {num}"
            for i, (num, color) in enumerate(CARDS[pattern])
        ]
        caption = "\n".join(rows + ["两张工单左右并列，有红色和蓝色。"])
        m.check_result(**(sample | dict(trace=sample["trace"].replace(visual, caption))))
        if speech:
            m.check_result(**fixture(reverse=True))
        trace, steps = sample["trace"], sample["steps"]

        def reject(**changes):
            nonlocal negative
            try:
                m.check_result(**(sample | changes))
            except Invalid:
                negative += 1
                return
            raise RuntimeError("negative fixture passed")

        reject(steps=steps[1:])
        reject(steps=steps + [("go_memory", "done")])
        reject(steps=steps[:-1] + [("bash", "failed")])
        reject(trace=trace.replace(visual, selected))
        for wrong in [
            caption + "\n纠正",
            caption + "\n蓝 1111",
            caption.replace(selected, distractor),
            caption.replace(selected, "左右红蓝" + selected),
        ]:
            reject(trace=trace.replace(visual, wrong))
        swapped = (
            visual.replace(selected, "#").replace(distractor, selected).replace("#", distractor)
        )
        reject(trace=trace.replace(visual, swapped))
        reject(trace=trace.replace("python3 ", "echo "))
        reject(trace=trace.replace("./" + script, "./other.py"))
        reject(trace=trace.replace("写入并核对 ", "写入并核对 3"))
        reject(trace=trace.replace('"exit_code": 0', '"exit_code": 1'))
        reject(trace=trace.replace('"timed_out": false', '"timed_out": true'))
        reject(trace=trace.replace('"truncated": false', '"truncated": true'))
        reject(trace=trace.replace('"stdout": "', '"stdout": "7'))
        reject(trace=trace + "工作区 export")
        reject(**fixture(f"unused={selected}\nprint({answer})"))
        reject(**fixture(code.replace(selected, distractor)))
        reject(**fixture(code.replace("//", "%").replace("-", "+").replace("*", "+")))
        reject(answer="已完成")
        reject(answer=answer + " 或 0")
        if speech:
            reject(trace=trace.replace(spoken, ""))
            reject(trace=trace.replace(spoken, {"右": "左", "蓝": "红"}[cue]))
            reject(trace=trace.replace(spoken, "左右红蓝"))
    print("PASS orders67", len(CASES), "JPEGs", 8, "positive", negative, "negative", SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", "--self-test", action="store_true")
    mode.add_argument("--paid", choices=CASES)
    args = cli.parse_args()
    check(__debug__ and sys.flags.isolated and m.CAP == 8, "isolated-checks-required")
    if args.offline:
        offline()
    else:
        print("orders67", args.paid, "chat cap", m.CAP, "suite", SUITE, flush=True)
        m.paid(args.paid)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("FAILED", str(exc) if isinstance(exc, Invalid) else type(exc).__name__, flush=True)
        sys.exit(1)
