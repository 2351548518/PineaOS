"""Board-only regression. One fixed plan per invocation, no shell or arbitrary jobs.

--idle-complexpass and --idle-interactive are offline.
--idle-paid-even uses MAP code generation. --idle-paid-planner2 uses the installed
synthetic digit.pcm and red7.jpg with MAP planning, vision, O5 and code generation.
"""

import json
import os
from pathlib import Path
import re
import secrets
import struct
import subprocess
import sys
import time

GOCTL = "/opt/pineacam/minicpm-go/goctl"
CASES = ("--idle-complexpass", "--idle-interactive", "--idle-paid-even", "--idle-paid-planner2")
DISPLAY = "设置/读取亮度/桌面"
MODE = "跑分/切换模式/桌面"
HIGH = DISPLAY + "/" + MODE + "/摸宠物"
REVERSE = MODE + "/" + DISPLAY
LOW = "桌面/读屏"
READ = "settings read home"
SELECT = "benchmark mode home"


def plan(case, level, panel):
    prefix = "qa" + secrets.token_hex(4)
    if case == "complexpass":
        count = 7 if level >= 60 else 5
        return "然后".join(
            (
                f"创建 {prefix}-orders.log OK\\nERROR 6\\nOK\\nerror 7\\nINFO\\nERROR 8\\nEND",
                f"执行 tail -n 6 {prefix}-orders.log | grep -i error | wc -l",
                "核对 3",
                "Lua local n=tonumber(input) local s=0 for i=1,n do s=s+i*i end return tostring(s)",
                f"保存 {prefix}-score.txt",
                f"执行 cat {prefix}-score.txt",
                f"若 >= 14 则 {DISPLAY} 否则 {LOW}",
                "Lua local p=input:match('(%d+)%%') return p",
                f"保存 {prefix}-level.txt",
                f"执行 cat {prefix}-level.txt",
                f"若 >= 60 则 {MODE}/摸宠物 否则 {LOW}",
                "执行 free -m",
                "执行 df -h",
                "执行 uptime",
                "本次执行日志",
                f"保存 {prefix}-journal.txt",
                f"执行 grep ui. {prefix}-journal.txt | wc -l",
                f"核对 {count}",
            )
        )
    if case == "interactive":
        return (
            "计算 1+1然后核对 2然后询问 请选择一个倍数然后Lua return tostring(tonumber(input)*3)"
            f"然后核对 15然后若 >= 15 则 {REVERSE} 否则 {LOW}然后本次日志"
        )
    if case == "even":
        return (
            f"编程 {prefix}.py 写一段有for循环的代码计算从1到20的偶数之和并打印，循环里使用变量累加"
            f"然后运行 {prefix}.py然后保存 {prefix}.txt然后执行 cat {prefix}.txt然后核对 110"
            f"然后若 >= 100 则 {HIGH} 否则 {LOW}然后保存 {prefix}-report.txt"
        )
    assert case == "planner2"
    # Reproduce the legacy QA49 control experiment without a UI preset.
    key = secrets.token_hex(4)
    return (
        "协作 digit.pcm red7.jpg 先调用视觉识别白色数字，再用双工模型听语音看图回答。"
        f"两边各只回答数字，最后核对。然后核验数字然后编程 run{key}.py 打印核验数字的平方，代码保留乘法"
        f"然后运行 run{key}.py然后保存 value{key}.txt然后执行 cat value{key}.txt"
        f"然后若 >= 40 则 {HIGH} 否则 {REVERSE}然后保存 report{key}.txt"
    )


def cli(*args):
    result = subprocess.run(
        [GOCTL, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True
    )
    data = json.loads(result.stdout)
    assert type(data) is dict and "error" not in data
    return data


def expect(case, level):
    if case == "complexpass":
        tools = "create exec check lua create exec branch lua create exec branch exec exec exec joblog create exec check"
        actions = {7: READ, 11: SELECT + " pet" if level >= 60 else "home read"}
    elif case == "interactive":
        tools, actions = "code check ask lua check branch joblog", {6: SELECT + " " + READ}
    elif case == "even":
        tools, actions = (
            "generate run create exec check branch create",
            {6: READ + " " + SELECT + " pet"},
        )
    else:
        tools, actions = (
            "coordinate agree generate run create exec branch create",
            {7: READ + " " + SELECT + " pet"},
        )
    expected = []
    for i, op in enumerate(tools.split(), 1):
        expected.append((i, op))
        if op == "coordinate":
            expected.extend([(i, "go_vision"), (i, "go_duplex")])
        expected.extend((i, "ui." + item) for item in actions.get(i, "").split())
    return expected


def verify_output(case, level, text):
    rows = re.findall(r"^(\d+)\. +(\w+) +(.+)$", text, re.M)
    expected = [(i, op) for i, op in expect(case, level) if not op.startswith(("ui.", "go_"))]
    assert [(int(i), op) for i, op, msg in rows] == expected
    assert text.startswith(f"完成 {len(rows)} 步\n")
    value = {int(i): msg for i, op, msg in rows}
    assert f"屏幕亮度 {level}%" in text
    if case != "complexpass" or level >= 60:
        assert "跑分 CV 1/5 → 显示 2/5" in text
    if case == "complexpass":
        count = "7" if level >= 60 else "5"
        assert [value[i] for i in (2, 3, 4, 6, 8, 10, 17, 18)] == [
            "3",
            "3",
            "14",
            "14",
            str(level),
            str(level),
            count,
            count,
        ]
        assert value[7].startswith(f"14 >= 14 成立 → {DISPLAY} · 屏幕亮度 {level}%")
        decision = f"成立 → {MODE}/摸宠物" if level >= 60 else f"不成立 → {LOW}"
        assert value[11].startswith(f"{level} >= 60 {decision} · ")
    elif case == "interactive":
        assert [value[i] for i in range(1, 6)] == ["2", "2", "已询问", "15", "15"]
        assert value[6].startswith(f"15 >= 15 成立 → {REVERSE}")
    elif case == "even":
        assert re.search(r"\bfor +\w+ +in +range\(", text) and value[2].endswith(" 110")
        assert value[4] == value[5] == "110" and value[6].startswith(f"110 >= 100 成立 → {HIGH}")
    else:
        assert "视觉 " in value[1] and " · O5 " in value[1] and value[2] == "7"
        assert value[4].endswith(" 49") and value[6] == "49"
        assert value[7].startswith(f"49 >= 40 成立 → {HIGH}")


def run(case, t):
    assert t.verified("minicpm_go") and t.verified("benchmark") and t.verified_port("settings")
    assert all(t.sdk_ready(n) for n in ("settings", "benchmark"))
    with t.maintenance(), open(t.DEVICE, "rb", buffering=0) as screen:
        fd = screen.fileno()
        t.verify(fd)
        os.set_blocking(fd, False)
        owner = t.idle()
        initial = t.lamp()
        assert initial % 950 == 0 and 10 <= initial // 950 <= 100
        level = initial // 950
        expected = expect(case, level)
        pages = ["system " + op[3:] for _, op in expected if op in ("ui.settings", "ui.benchmark")]
        command = plan(case, level, t.Panel)
        views = []
        event = struct.Struct("@llHHi")

        def sample():
            assert not t.pressed(fd), "User touch"
            # Detect even a contact that both started and ended during a CLI call.
            while True:
                try:
                    data = os.read(fd, 64 * event.size)
                except BlockingIOError:
                    break
                assert data
                for _, _, kind, code, val in event.iter_unpack(data):
                    assert not (
                        (kind == 1 and code == 330 and val)
                        or (kind == 3 and code == 57 and val >= 0)
                        or (kind == 0 and code == 3)
                    ), "Input changed"
            assert not (t.BUSY.exists() or t.PENDING.exists() or t.remaining())
            state = t.state()
            assert state.startswith(f"{owner[0]} ") and t.lamp() == initial and t.counts() > 0
            page = state.split(" ", 1)[1]
            if not views or views[-1] != page:
                views.append(page)
                seen = [x for x in views if x != "home"]
                assert seen == pages[: len(seen)] and views[0] == "home", "Unexpected foreground"
                print(round(time.monotonic() - start, 3), state, initial, flush=True)
            return page

        assert t.only("pinea_desk") == owner and t.state() == f"{owner[0]} home"
        assert not any(j["state"] in ("queued", "running") for j in t.call("background")["jobs"])
        assert not Path("/var/lib/minicpm-go/desktop.request").exists()
        print("task", command, flush=True)
        start = time.monotonic()
        sample()
        response = cli("run", command)
        jid = str(response["id"])
        assert re.fullmatch("[1-9][0-9]{0,8}", jid)
        finished = answered = False
        try:
            assert response["state"] == "queued"
            print("job", jid, flush=True)
            due = 0
            limit = 110 if case in ("planner2", "even") else 32
            while time.monotonic() - start < limit:
                sample()
                if time.monotonic() < due:
                    time.sleep(0.021)
                    continue
                data = cli("job", jid)
                assert str(data["id"]) == jid and data["kind"] == "chat"
                state = data["state"]
                assert state in ("queued", "running", "paused", "done", "failed", "cancelled")
                finished = state in ("done", "failed", "cancelled")
                sample()
                if finished:
                    break
                if state == "paused":
                    assert case == "interactive" and not answered and views == ["home"]
                    assert data["output"].splitlines()[0] == "请选择一个倍数"
                    assert str(cli("reply", jid, "5")["id"]) == jid
                    answered = True
                    print("reply 5", flush=True)
                due = time.monotonic() + 0.18
            assert finished, "Job timeout"
        finally:
            if not finished:
                cli("cancel", jid)
        elapsed = time.monotonic() - start
        rows = cli("log", jid)["steps"]
        rows.sort(key=lambda r: (int(r["seq"]), int(r["ord"])))
        assert all(str(row["job"]) == jid for row in rows)
        print(state, "elapsed", round(elapsed, 3), "steps", len(rows))
        print("receipts", " ".join(r["tool"] + "=" + r["state"] for r in rows))
        print(data["output"], flush=True)
        assert state == "done" and answered == (case == "interactive")
        assert all(r["state"] == "done" for r in rows)
        repaired = [r for r in rows if r["tool"] == "repair"]
        assert len(repaired) <= 1
        if repaired:
            seq = int(repaired[0]["seq"])
            assert (seq, "generate") in expected and int(repaired[0]["ord"]) == 2
        assert [(int(r["seq"]), r["tool"]) for r in rows if r["tool"] != "repair"] == expected
        verify_output(case, level, data["output"])
        assert sample() == "home" and [x for x in views if x != "home"] == pages
        assert t.idle() == owner and sample() == "home"


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in CASES:
        raise SystemExit(__doc__ + "\nChoose exactly one: " + " | ".join(CASES))
    if sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit("Run on the idle board as root, with Python -IBu.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
    import qa_agent_handoff as board

    if "-paid-" in sys.argv[1]:
        print("将调用个人 MAP，可能消耗积分。仅使用固定测试内容。", file=sys.stderr, flush=True)
    run(sys.argv[1].split("-")[-1], board)
