"""Paired-board integration case. Run from the PineaDesk release tree as root.
Uses the installed composer, real MAP and physical UI with a fixed test goal.
'visual' transmits a real benchmark-selection screenshot. Other cases use
labels only. No recording, benchmark start, settings write, or live camera.
"""

import sys, json, os, subprocess, time
from pathlib import Path

sys.path[:0] = ["tools", "tests"]
import argparse

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--paid", action="store_true", required=True)
parser.add_argument("--case", choices=("yes", "no", "visual", "imu", "long"), required=True)
args = parser.parse_args()
assert __debug__ and os.geteuid() == 0
from activate import idle
from device import state, lamp, counts, pressed, DEVICE


def go(*args):
    return json.loads(
        subprocess.check_output(["/opt/pineacam/minicpm-go/goctl", *args], timeout=10)
    )


pid = idle()[0]
orig = lamp()
assert orig > 0
assert counts() > 0
cases = {
    "yes": "先问我一个数字，收到回答后用代码把它乘以9，如果结果超过60就去设置查看亮度，否则摸一下宠物。",
    "no": "先问我一个数字，收到回答后用代码把它乘以9，如果结果超过60就去设置查看亮度，否则摸一下宠物。",
    "visual": "打开跑分，用截图看一眼当前页面，点选 NPU 模式，再切到 CPU 模式，看清选中状态。回到桌面，然后打开设置查看屏幕亮度，返回桌面。",
    "imu": "打开姿态解算，先观察屏幕，暂停显示，等确认画面中有继续显示后再点它恢复，然后回桌面，打开跑分并切换到显示，最后回桌面。",
    "long": "请调用测量摘要 MCP 插件求 12、16、20 的平均值。利用它的返回值，在终端写一个 Python 程序并运行，打印 1 到该整数的平方和。结果超过1000时，先打开跑分并切到 CPU，回到桌面，接着打开设置看亮度，再回桌面，最后打开姿态解算，暂停显示、恢复显示、返回桌面。否则只摸一下宠物。",
}
cmd = "agent-goal " + cases[args.case]
print("task", cmd[11:], flush=True)
with open(DEVICE, "rb", buffering=0) as fd:
    assert not pressed(fd.fileno()) and state() == str(pid) + " home"
    start = time.monotonic()
    from panel import Panel
    import harness

    sid = harness.call("timeline")["session"]["id"]
    assert str(sid) == "3" and not any(Path("/var/lib/minicpm-go").glob("*-shared-3.json"))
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
    action = ui.tap(524, 425)
    assert len(sent) == 1
    jid = str(sent[0]["id"])
    print("installed UI composer plain goal → single job")
    print("job", jid, flush=True)
    seen = ""
    last = 0
    answered = False
    while time.monotonic() - start < 140:
        if (
            time.monotonic() - start > 25
            and sum(x["tool"] == "go_skill" for x in go("log", jid)["steps"]) > 4
        ):
            go("cancel", jid)
            raise RuntimeError("cyclic retrieval")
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
        if not view.startswith(str(pid) + " "):
            raise RuntimeError("launcher pid changed")
        if time.monotonic() - last > 0.4:
            r = go("job", jid)
            last = time.monotonic()
            if r["state"] == "paused" and "先问我一个数字" in cmd and not answered:
                value = "7" if args.case == "yes" else "4"
                go("reply", jid, value)
                answered = True
                print("reply", value)
                continue
            if r["state"] not in ("running", "queued"):
                break
        time.sleep(0.085)
    else:
        go("cancel", jid)
        raise TimeoutError("test budget exhausted")
    rows = go("log", jid)["steps"]
    print(r["state"], "elapsed", round(time.monotonic() - start, 3), "steps", len(rows))
    print("receipts", " ".join(x["tool"] + "=" + x["state"] for x in reversed(rows)))
    print(r["output"][:6500])
    assert state() == str(pid) + " home" and lamp() == orig
    assert r["state"] == "done" and not any(
        x["state"] in ("unknown", "skipped", "running") for x in rows
    )
    tools = [x["tool"] for x in rows if x["state"] == "done"]
    if args.case in ("yes", "no"):
        assert answered and "bash" in tools
        assert ("go_pet" in tools) == (args.case == "no") and ("open_app" in tools) == (
            args.case == "yes"
        )
        assert ('"stdout":"' + ("63" if args.case == "yes" else "36") + '\\n"') in r["output"]
    if args.case == "long":
        assert "mcp_measure" in tools and "bash" in tools and "go_pet" not in tools
        assert tools.count("open_app") == tools.count("return_home") == 3 and "1496" in r["output"]
    if args.case == "visual":
        assert "see_screen" in tools
