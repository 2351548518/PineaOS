"""Validate the saved QA49 board transcripts, without opening a device."""

import re
import sys
from pathlib import Path


DEFAULT = Path(__file__).resolve().parents[1] / "docs" / "qa49"
CASES = ("red", "blue", "complexpass", "conflict", "planner2")
RED = "settings read home benchmark mode home pet".split()
BLUE = "benchmark mode home settings read home".split()
COMPLEX = (
    "create exec check lua create exec branch lua create exec branch "
    "exec exec exec joblog create exec check"
).split()
PLANNER = "coordinate agree generate run create exec branch create".split()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def single(pattern, text, what):
    hits = list(re.finditer(pattern, text, re.MULTILINE))
    require(len(hits) == 1, "缺失或重复的" + what)
    return hits[0].groups()


def check_digits(lines, visual, spoken):
    for step, op, digit in ((1, "vision", visual), (2, "duplex", spoken)):
        words = lines[step].split(maxsplit=step)
        require(len(words) == step + 1 and words[-2] == f"{digit}.jpg", op + " 样本不符")
        # Never count a digit in an image filename as recognition evidence.
        digits = words[-1].translate(str.maketrans("零一二三四五六七八九", "0123456789"))
        require(re.findall(r"\d+", digits) == [digit[-1]], op + " 识别结果错误")


def check_planner(text, lines, rows):
    """Bind the tool outputs and saved artifacts to the requested inputs and branch."""
    (task,) = single(r"^task +(.+)$", text, "任务原文")
    (suffix,) = single(r"然后编程 run([a-f0-9]{8})\.py ", task, "文件标识")
    script, value, report = f"run{suffix}.py", f"value{suffix}.txt", f"report{suffix}.txt"
    high = "设置/读取亮度/桌面/跑分/切换模式/桌面/摸宠物"
    low = "跑分/切换模式/桌面/设置/读取亮度/桌面"
    require(
        task
        == (
            "协作 digit.pcm red7.jpg 先调用视觉识别白色数字，再用双工模型听语音看图回答。"
            "两边各只回答数字，最后核对。"
            f"然后核验数字然后编程 {script} 打印核验数字的平方，代码保留乘法"
            f"然后运行 {script}然后保存 {value}然后执行 cat {value}"
            f"然后若 >= 40 则 {high} 否则 {low}然后保存 {report}"
        ),
        "规划器输入、文件或分支与任务不符",
    )
    require(
        re.fullmatch(
            r"digit\.pcm red7\.jpg 视觉 7 · O5 画面中的白色数字是[7七]。"
            r" · 两份观察结果一致，均为数字[7七]。",
            lines[1],
        )
        and lines[2] == "7",
        "视觉、双工和核验结果不一致",
    )
    require(
        lines[3] == f"{script} print(7*7)"
        and lines[4] == f"{script} 49"
        and lines[5] == f"{value} 写入后已回读核对，2 字节"
        and lines[6] == "49",
        "生成的乘法、运行结果或数值文件回读不符",
    )
    require(
        [row[2] for row in rows] == ["home", "system settings", "home", "system benchmark", "home"],
        "规划器跨应用采样缺失或顺序错误",
    )
    require(
        lines[7] == f"49 >= 40 成立 → {high} · 屏幕亮度 61% · 跑分 CV 1/5 → 显示 2/5",
        "跨应用分支、亮度或模式切换回执不符",
    )
    require(
        lines[8] == f"{report} 写入后已回读核对，{len(lines[7].encode('utf8'))} 字节",
        "最终报告文件或回读长度不符",
    )


def validate(case, text):
    """Match independent page samples, execution receipts and the final answer."""
    require(case in CASES, "未知场景")
    text = text.replace("\r\n", "\n")
    (job,) = single(r"^job +(\d+) *$", text, "任务编号")
    status, elapsed, steps = single(
        r"^(\w+) +elapsed +(\d+(?:\.\d+)?) +steps +(\d+) *$", text, "终态"
    )
    elapsed, steps = float(elapsed), int(steps)
    rows = re.findall(r"^(\d+(?:\.\d+)?) +(\d+) +(.+?) +(\d+) *$", text, re.M)
    require(rows and rows[0][2] == rows[-1][2] == "home", "缺少起始或结束桌面")
    stamps = [float(r[0]) for r in rows]
    require(
        0 < elapsed < float("inf") and stamps == sorted(stamps) and stamps[-1] <= elapsed + 0.01,
        "采样时间与任务耗时不符",
    )
    require(len({r[1] for r in rows}) == 1, "桌面进程发生变化")
    pages = [r[2] for r in rows if r[2] != "home"]
    (receipt,) = single(r"^receipts +(.+)$", text, "执行回执")
    tokens = receipt.split()
    require(
        len(tokens) == steps and all(re.fullmatch(r"[\w.-]+=\w+", t) for t in tokens),
        "回执数与步骤数不符，或回执格式错误",
    )
    outcomes = re.findall(r"^(\d+)\. +(\w+) +(.+)$", text, re.M)
    lines = {int(i): value for i, op, value in outcomes}
    summary = f"{case} job {job}  {steps} 步  {elapsed:.3f} 秒"
    if case == "conflict":
        require(
            status == "failed" and tokens == ["vision=done", "duplex=done", "agree=failed"],
            "冲突未准确停止在 agree",
        )
        require(
            not pages
            and not re.search(
                r"\bui\.|\bsystem\s+|^\d+\.\s*(?:branch|exec|lua)\b|完成\s*\d+\s*步", text, re.M
            ),
            "识别冲突后出现了界面或后续操作",
        )
        require(
            [(i, op) for i, op, value in outcomes] == [("1", "vision"), ("2", "duplex")],
            "冲突后仍有动作输出",
        )
        check_digits(lines, "red7", "blue2")
        return summary + "  已阻止执行"

    require(status == "done" and all(t.endswith("=done") for t in tokens), "存在未完成步骤")
    names = [t.split("=")[0] for t in tokens]
    main = [n for n in names if not n.startswith(("ui.", "go_"))]
    ui = [n[3:] for n in names if n.startswith("ui.")]
    expected = BLUE if case == "blue" else RED
    require(ui == expected, "界面动作顺序不符")
    require(
        pages == ["system " + n for n in expected if n in ("settings", "benchmark")],
        "实际前台页面顺序不符",
    )
    require(
        [(i, op) for i, op, value in outcomes] == [(str(i), op) for i, op in enumerate(main, 1)],
        "正文步骤与回执不符",
    )
    expected_names = []
    for i, name in enumerate(main, 1):
        expected_names.append(name)
        if name == "coordinate" and case == "planner2":
            expected_names.extend(("go_vision", "go_duplex"))
        if name == "branch":
            segment = expected if case != "complexpass" else RED[:3] if i == 7 else RED[3:]
            expected_names.extend("ui." + n for n in segment)
    require(names == expected_names, "工具选择、调用次序或所属分支错误")
    (count,) = single(r"^完成\s*(\d+)\s*步 *$", text, "主步骤汇总")
    require(
        int(count) == len(main) == {"complexpass": 18, "planner2": 8}.get(case, 9), "主步骤数量不符"
    )
    require(
        re.search(r"屏幕亮度\s*(?:100|[1-9]?\d)%", text)
        and re.search(r"跑分\s*CV\s*1/5\s*→\s*显示\s*2/5", text),
        "缺少亮度读数或跑分模式变化的证据",
    )
    if case == "planner2":
        require(main == PLANNER and steps == 17, "规划器主步骤或工具回执数量错误")
        check_planner(text, lines, rows)
    elif case == "complexpass":
        require(main == COMPLEX and steps == 25, "复杂场景主步骤或分支数量错误")
        require(
            [lines[i] for i in (2, 3, 4, 6, 8, 10, 17, 18)]
            == ["3", "3", "14", "14", "61", "61", "7", "7"],
            "复杂任务运算结果或回读错误",
        )
        require(
            lines[7].startswith("14 >= 14 成立 →")
            and "屏幕亮度 61%" in lines[7]
            and lines[11].startswith("61 >= 60 成立 →")
            and "跑分 CV 1/5 → 显示 2/5" in lines[11],
            "复杂任务分支与界面读数不符",
        )
    else:
        require(
            main == "vision duplex agree generate run create exec branch create".split(),
            "多模态任务主步骤顺序不符",
        )
        digit, result, decision = ("7", "49", "成立") if case == "red" else ("2", "4", "不成立")
        sample = "red7" if case == "red" else "blue2"
        check_digits(lines, sample, sample)
        require(
            lines[3] == digit and lines[5].endswith(" " + result) and lines[7] == result,
            "核验、程序输出或回读值与预期不符",
        )
        require(
            re.search(r"^8\.\s*branch\s+" + result + r"\s*>=\s*40\s*" + decision, text, re.M),
            "依据平方值选择的分支错误",
        )
    return summary + "  界面与回执一致"


def main(args):
    if len(args) > 1:
        print("usage: python tests/qa_validate.py [log_directory]", file=sys.stderr)
        return 2
    folder = Path(args[0]) if args else DEFAULT
    failed = 0
    for case in CASES:
        path = folder / f"job49-{case}.log"
        try:
            require(not path.is_symlink() and path.is_file(), "缺少普通日志文件")
            print("PASS", validate(case, path.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError) as exc:
            print("FAIL", path.name, exc, file=sys.stderr)
            failed += 1
    return int(failed != 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
