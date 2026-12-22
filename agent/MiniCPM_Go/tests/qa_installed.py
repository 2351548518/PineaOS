"""Opt-in panel input against the installed board service. Synthetic, local, no sensors."""

from pathlib import Path
import sys, time, os

sys.path.insert(0, "/maixapp/apps/minicpm_go")
from panel import Panel
import harness


def test():
    assert os.geteuid() == 0 and __debug__
    assert Path("/run/pineadesk/state").read_text().strip().endswith(" home")
    sid = harness.call("timeline")["session"]["id"]
    assert harness.execution_mode(sid) == "full"
    job = []

    def guarded(route, **fields):
        assert route == "agent" and fields == dict(
            op="local", text="计算 6*7然后核对 42", _sid=str(sid)
        )
        assert not job
        ref = harness.call(route, **fields)
        job.append(ref["id"])
        return ref

    p = Panel(guarded)
    p.sid = sid
    p.handle("compose")
    for point in [(121, 142), (337, 142), (250, 237)]:
        p.render()
        p.tap(*point)
    assert p.input_text == "本机任务 计算 6*7然后核对 42"
    p.render()
    p.tap(524, 425)
    assert p.page == "首页" and len(job) == 1
    for i in range(80):
        result = harness.call("tasks", op="get", _sid=str(sid), id=job[0])
        if result["state"] not in ("running", "queued"):
            break
        time.sleep(0.08)
    assert result["state"] == "done" and "42" in result["output"] and result["verify"] == "4"
    log = harness.call("agent", op="log", id=job[0], _sid=str(sid))
    assert [(r["tool"], r["state"]) for r in log["steps"]] == [("check", "done"), ("code", "done")]
    print("installed UI OK: compose -> examples -> local -> send -> 42 (2 receipts)")


if __name__ == "__main__" and sys.argv[1:] == ["--local-only"]:
    test()
