"""Build the QA67 public evidence table locally. No board access or API calls.

Run python -IB tools/report_business.py after fetching the tests/audit_business.py snapshot.
"""

import collections
import importlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "chat67"
sys.path.insert(0, str(ROOT / "tests"))
from suite_names import MODULES

SUITES = {
    "selectors67": "选择和还原",
    "business67": "跨应用菜单",
    "preview67": "本地预览",
    "depth67": "传感器与控制",
    "files67": "文件与程序",
    "orders67": "合成工单",
    "follow67": "改述与覆盖补测",
    "album67": "相册排序",
    "pairs67": "新组合",
    "reverse67": "逆序对照",
    "selected67": "选中项对照",
}


def records(file):
    return [
        json.loads(s) for s in (BUILD / file).read_text(encoding="utf8").splitlines() if s.strip()
    ]


def prompt(row):
    assert row['suite'] in SUITES
    mod = importlib.import_module(MODULES[row["suite"]])
    k = row["case"]
    if row["suite"] == "orders67":
        return mod.assignment(k, "sample")[0]
    trial = mod.CASES[k - 1]
    return trial.prompt + (" 追问后给定「" + trial.reply + "」" if trial.reply else "")


def count(rows):
    ok = [r for r in rows if r["outcome"] == "ok"]
    done = [r for r in rows if r["state"] == "done"]
    assert all(r["state"] == "done" for r in ok)
    cross = [r for r in rows if len(r["targets"]) > 1]
    return dict(
        n=len(rows),
        ok=len(ok),
        done=len(done),
        cross=len(cross),
        cross_ok=sum(r["outcome"] == "ok" for r in cross),
        covered=len({p["app"] for r in ok for p in r["receipts"]}),
        tapped_pass=len({p["app"] for r in ok for p in r["receipts"] if p["op"] == "tap_control"}),
    )


def line(*columns):
    return (
        "| " + " | ".join(str(x).replace("|", "&#124;").replace("\n", " ") for x in columns) + " |"
    )


def table(*headers):
    return [line(*headers), line(*(["---"] * len(headers)))]


def main():
    assert __debug__, "run with checks enabled"
    audit = json.loads((BUILD / "audit67.json").read_text(encoding="utf8"))
    rows = audit["records"]
    by_job = {r["job"]: r for r in rows}
    assert len(rows) == len(by_job) == audit["summary"]["all"]["n"]
    off = records("offscreen67.jsonl")
    apps = {r["app"]: r for r in off[:-1] if r["ok"]}
    assert len(apps) == off[-1]["passed"] == 51
    review = records("review67.jsonl")
    assert len(review) == len({t["job"] for t in review})
    for t in review:
        assert t["baseline"] == (by_job[t["job"]]["outcome"] == "ok") and t["status"] == 200
    grouped = {
        "A 首轮": [r for r in rows if r["cohort"] == "A"],
        "B / C 补测": [r for r in rows if r["cohort"] in ("B", "C")],
        "D 新组合": [r for r in rows if r["cohort"] == "D"],
        "E 逆序对照": [r for r in rows if r["cohort"] == "E"],
        "F 选中项对照": [r for r in rows if r["cohort"] == "F"],
        "合计": rows,
    }
    assert sum(map(len, list(grouped.values())[:-1])) == len(rows)
    out = [
        "# MiniCPM Go 真机验收明细",
        "",
        "本表由本地审计快照生成。所有任务均保留首次判定，补测与原题独立列出。"
        "「整条通过」要求满足该题的操作、结果和答复约束，应用出现次数不能当作独立通过次数。",
        "",
        *table(
            "批次",
            "任务数",
            "系统报完成",
            "整条通过",
            "跨应用通过 / 跨应用题",
            "通过任务涉及应用",
            "其中有点击",
        ),
    ]
    for name, group in grouped.items():
        if not group:
            continue
        c = count(group)
        print(name, c)
        out.append(
            line(
                name,
                c['n'],
                c['done'],
                c['ok'],
                f"{c['cross_ok']} / {c['cross']}",
                c['covered'],
                c['tapped_pass'],
            )
        )
    out += [
        "",
        "## 应用覆盖",
        "",
        "点击只统计同一应用前台记录和新版本控件回执同时存在的操作。VIN 增长表示预览期间帧计数有增加。"
        "离屏检查使用已安装的 Rust 库和合成输入。通过任务列列出包含该应用回执的整条合格任务。",
        "",
        *table("应用", "标识", "离屏断言", "前台任务号", "确认点击数", "VIN 增长", "通过任务号"),
    ]
    all_taps = 0
    for app, static in sorted(apps.items()):
        hits = []
        taps = 0
        title = None
        live = False
        for r in rows:
            for i, p in enumerate(r["receipts"]):
                if p["app"] != app:
                    continue
                if p["op"] == "open_app":
                    title = title or p["title"]
                    if app in r.get("foreground", []):
                        hits.append(r["job"])
                if p["op"] == "tap_control":
                    assert i > 0 and app in r.get("foreground", [])
                    prev = r["receipts"][i - 1]
                    assert prev["app"] == app and p["rev"] > prev["rev"] and p.get("action")
                    taps += 1
            live |= r.get("vin_delta", {}).get(app, 0) > 0
        assert title and hits and taps
        all_taps += taps
        passed = [
            str(r["job"])
            for r in rows
            if r["outcome"] == "ok" and any(p["app"] == app for p in r["receipts"])
        ]
        out.append(
            line(
                title,
                app,
                static["checks"],
                "、".join(map(str, sorted(set(hits)))),
                taps,
                "有" if live else "—",
                "、".join(passed) or "—",
            )
        )
    assert all_taps == audit["summary"]["all"]["taps"]
    out += [
        "",
        "## 逐条结果",
        "",
        "应用顺序取自打开窗口的回执。没有窗口操作的工单和文件题用横线表示。"
        "判定有变动时，箭头左边为最初打分，右边为同一条执行记录的校正结果。"
        "任务 806 和 867 采样时在等答复，收尾已取消。867 的补充回答另行记录。",
        "",
        *table("任务号", "组别", "系统状态", "独立验收", "窗口顺序", "工具步数", "点击数"),
    ]
    for r in rows:
        result = r["outcome"] if r["outcome"] == r["first"] else r["first"] + " → " + r["outcome"]
        titles = [p["title"] for p in r["receipts"] if p["op"] == "open_app"]
        out.append(
            line(
                r["job"],
                r["cohort"] + " " + SUITES[r["suite"]],
                r["state"],
                result,
                " → ".join(titles) or "—",
                len(r["steps"]),
                sum(p["op"] == "tap_control" for p in r["receipts"]),
            )
        )
    out += [
        "",
        "## 同一次操作的答复复核",
        "",
        "仅回放已执行且符合筛选条件的公开控件记录。复核不执行工具，不更改上表成绩。",
        "",
        *table("原答复", "复核答复", "条数", "任务号"),
    ]
    for a, b in [(True, True), (False, True), (True, False), (False, False)]:
        ids = [str(t["job"]) for t in review if (t["baseline"], t["review"]) == (a, b)]
        out.append(line("通过" if a else "未过", "通过" if b else "未过", len(ids), "、".join(ids)))
    out += [
        "",
        "## 提交给智能体的测试要求",
        "",
        "工单题的随机文件名统一写为 sample。追问后的答复单列在原指令后。",
        "",
        *table("任务号", "合成指令"),
    ]
    out.extend(line(r["job"], prompt(r)) for r in rows)
    (ROOT / "docs" / "business_cases.md").write_text("\n".join(out) + "\n", encoding="utf8")
    print("验收分类", collections.Counter(r["outcome"] for r in rows))


if __name__ == "__main__":
    main()
