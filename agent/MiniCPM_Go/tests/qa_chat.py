"""Use installed Panel in a test process. No synthetic taps into a live chat or private input.
Only plain user requests are submitted, never a plan or any expected tool sequence.
The screen operations are real. Test assets and questions only are sent to MAP.
Use a disposable QA session with copies of the named public samples in its files
directory. The ordinary agent never substitutes an installed demo for a file.
"""

import sys, json, os, subprocess, time, re
from pathlib import Path

if not __debug__ or sys.argv[1:] not in (
    ["--paid-red"],
    ["--paid-blue"],
    ["--paid-file"],
    ["--paid-interact"],
    ["--paid-orders"],
):
    raise SystemExit(
        "On the idle board only. Paid MAP tests: --paid-red, --paid-blue, --paid-file, --paid-orders or --paid-interact"
    )
root = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(root / "tools"), str(root / "tests"), "/maixapp/apps/minicpm_go"]
from activate import idle
from device import state, lamp, counts, pressed, DEVICE


def go(*args):
    return json.loads(
        subprocess.check_output(["/opt/pineacam/minicpm-go/goctl", *args], timeout=10)
    )


pid = idle()[0]
orig = lamp()
assert 9500 <= orig <= 95000
assert counts() > 0
case = sys.argv[1][7:]
import secrets

name = "qa" + secrets.token_hex(4) + ".txt"
if case == "orders":
    name = name[:-4] + ".py"
    goal = f"帮我写一份能重复使用的 Python 程序，保存到 {name}，统计三类订单的金额总和。数据是 A 12、B 8、A 17、C 20、B 11，使用函数和字典。用终端运行这个文件，按金额最高的类别决定动作，A 就去设置看亮度并切换跑分模式，B 就摸一下宠物，C 就读取桌面。"
elif case == "file":
    goal = f"我想知道1到12每个数的平方和，用代码算，保存到 {name} 再用终端读取。结果大于600就去设置看亮度并打开跑分切换模式。"
elif case == "interact":
    goal = "先问我一个数字，收到回答后用代码把它乘以9，如果结果超过60就去设置查看亮度，否则摸一下宠物。"
else:
    photo = "red7.jpg" if case == "red" else "blue2.jpg"
    goal = f"请用视觉模型看 {photo}，再用双工模型结合这张图回答 digit.pcm 里说的问题。两边得到的数字一致时用代码算它的平方。平方超过40就打开跑分切换模式再去设置查看亮度，否则只摸摸宠物。"
cmd = "agent-goal " + goal
print("task", cmd[11:], flush=True)
with open(DEVICE, "rb", buffering=0) as fd:
    assert not pressed(fd.fileno()) and state() == str(pid) + " home"
    start = time.monotonic()
    from panel import Panel
    import harness

    sid = harness.call("timeline")["session"]["id"]
    assert harness.execution_mode(sid) == "full"
    sent = []

    def call(route, **opts):
        if route == "agent":
            assert not sent and opts["op"] == "local" and opts["text"] == cmd
            sent.append(harness.call(route, **opts))
            return sent[-1]
        if route == "apps":
            return harness.call(route, **opts)
        raise RuntimeError("Unexpected route: " + route)

    ui = Panel(call)
    ui.sid = sid
    ui.handle("compose")
    ui.input_text = cmd[11:]
    ui.render()
    assert not hasattr(ui, "linked_plan") and not any("example" in str(k) for _, k in ui.actions)
    assert ui.tap(524, 425) == "home-os"
    jid = str(sent[0]["id"])
    print("installed UI composer plain goal → single job")
    print("job", jid, flush=True)
    seen = ""
    last = 0
    answered = False
    pages = []
    while time.monotonic() - start < 87:
        if pressed(fd.fileno()):
            try:
                go("cancel", jid)
            except Exception:
                pass
            raise RuntimeError("user took over")
        view = state()
        if view != seen:
            print(round(time.monotonic() - start, 2), view, lamp(), flush=True)
            seen = view
            pages.append(view.split(" ", 1)[1])
        if not view.startswith(str(pid) + " "):
            raise RuntimeError("launcher pid changed")
        if time.monotonic() - last > 0.4:
            r = go("job", jid)
            last = time.monotonic()
            if r["state"] == "paused" and case == "interact" and not answered:
                assert pages == ["home"] and not pressed(fd.fileno())
                go("reply", jid, "7")
                answered = True
                print("test answer 7", flush=True)
                continue
            if r["state"] not in ("running", "queued"):
                break
        time.sleep(0.042)
    rows = go("log", jid)["steps"]
    print(r["state"], "elapsed", round(time.monotonic() - start, 3), "steps", len(rows))
    print("receipts", " ".join(x["tool"] + "=" + x["state"] for x in reversed(rows)))
    print(r["output"][:8000])
    assert state() == str(pid) + " home" and lamp() == orig
    assert r["state"] == "done"
    calls = [x["tool"] for x in reversed(rows) if x["state"] == "done"]
    screen = [x for x in pages if x != "home"]
    outputs = [
        json.loads(s.split(" → ", 1)[1])
        for s in r["output"].splitlines()
        if s.startswith("bash → ")
    ]
    assert "bash" in calls and outputs and not outputs[-1]["exit_code"]
    if case == "orders":
        assert any(
            all(
                re.search(r"\b" + k + r"\b['\" ]*[=:：]\s*" + v + r"\b", x["stdout"])
                for k, v in {"A": "29", "B": "19", "C": "20"}.items()
            )
            and x["exit_code"] == 0
            for x in outputs
        )
        assert "工作区 " + name in r["output"] and "python3 " + name in r["output"]
        assert screen == ["system settings", "system benchmark"]
        print("PASS actual script and applications. Verify the saved program separately.")
        sys.exit(0)
    expected = dict(red="49", blue="4", file="650", interact="63")[case]

    def contains_result(x):
        return (
            x["exit_code"] == 0
            and not x["timed_out"]
            and re.search(r"(?<![0-9.\-])" + expected + r"(?![0-9.])", x["stdout"])
        )

    assert any(contains_result(x) for x in outputs)
    if case in ("red", "blue"):
        assert {"go_vision", "go_duplex"} <= set(calls)
        assert screen == (["system benchmark", "system settings"] if case == "red" else [])
        assert ("ui.pet" in calls) == (case == "blue")
    elif case == "file":
        assert (
            "cat " + name in r["output"]
            and "工作区 " + name in r["output"]
            and contains_result(outputs[-1])
        )
        assert screen == ["system settings", "system benchmark"]
    else:
        assert (
            answered
            and any(x["tool"] == "go_ask" and x["state"] == "review" for x in rows)
            and screen == ["system settings"]
        )
    print("PASS observed outputs, tools and device state")
