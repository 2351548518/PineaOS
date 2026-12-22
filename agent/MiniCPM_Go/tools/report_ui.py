"""Build the offline, per-goal acceptance table. Validate every raw attempt."""

import sys
from pathlib import Path
from collections import defaultdict, Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from verify_ui_evidence import audit, defaults, OUT
from qa_goals import BY_ID


def render():
    report = audit(defaults())
    rows = defaultdict(list)
    for item in report["attempts"]:
        rows[item["case"]].append(item)
    stats = report["apps"], report["branches"]
    lines = [
        "# MiniCPM Go 真机自然语言验收",
        "",
        "每次运行都使用独立测试会话。真实模型看到目标与获准的控件信息，在真板上逐步执行。评分器独立核对操作顺序、页面变化、初始状态、条件分支和桌面是否空闲。仅打开应用不算通过。",
        "",
        "以下为开发期间多个版本的累计记录。末次列只代表该题最近一次实测，未对最终固件重新跑完全部题。不同题的末次版本可能不同。",
        "",
        "| 项目 | 首轮通过 | 复试通过 | 末次通过 | 请求数 |",
        "|---|---:|---:|---:|---:|",
    ]
    for title, g in zip(("单应用", "跨应用条件"), stats):
        lines.append(
            f'| {title} | {g["first_pass"]}/{g["expected"]} | {g["retry_pass"]}/{g["retries"]} | {g["latest_pass"]}/{g["expected"]} | {g["requests"]} |'
        )
    lines.extend(
        [
            "",
            f'共 {report["rounds"]} 轮，其中 {report["passed"]} 轮通过。MAP 请求计数为 {report["final_counter"]}，包括失败请求。',
            "",
            "## 按批次查看",
            "",
            "| 原始证据 | 通过轮数 | 请求数 |",
            "|---|---:|---:|",
        ]
    )
    passed = Counter(t["log"] for t in report["attempts"] if t["ok"])
    for f in report["files"]:
        n = f["log"]
        lines.append(f'| [{n}](./{n}) | {passed[n]}/{f["rounds"]} | {f["requests"]} |')
    for tag, title in ((False, "单应用"), (True, "跨应用条件")):
        lines.extend(
            [
                "",
                "## " + title,
                "",
                "按时间从左到右排列。每次尝试均链接到对应批次，文件名中的 final 是一次开发批次名称。",
                "",
                "| 自然语言目标 | 实测结果 | 末次耗时 |",
                "|---|---|---:|",
            ]
        )
        for k, goal in BY_ID.items():
            if k.startswith("branch_") != tag:
                continue
            history = rows[k]
            results = " → ".join(
                '[{}](./{}#L{})'.format('通过' if t["ok"] else t["reason"], t["log"], t["line"])
                for t in history
            )
            elapsed = str(history[-1]["seconds"]) + " 秒" if history else "未运行"
            lines.append(f'| {goal["goal"]} | {results} | {elapsed} |')
    lines += [
        "",
        "## 重算",
        "",
        "在项目根目录执行以下命令。",
        "",
        "    python -IB tests/verify_ui_evidence.py",
        "    python -IB tools/report_ui.py",
        "",
    ]
    (OUT / "acceptance.md").write_text("\n".join(lines), encoding="utf8")


if __name__ == "__main__":
    render()
