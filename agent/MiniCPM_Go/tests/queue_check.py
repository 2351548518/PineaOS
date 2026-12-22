"""Run an isolated instance of the installed engine with the real low-privilege worker."""

import os, sys, tempfile, secrets, time, subprocess
from pathlib import Path

sys.path.insert(0, "/maixapp/apps/minicpm_go")
import harness


def go(**kwargs):
    return harness.call("tasks", **kwargs)


def state(jid, expected):
    for _ in range(100):
        got = go(op="get", id=jid)
        if got["state"] == expected:
            return got
        if got["state"] == "failed":
            break
        time.sleep(0.08)
    raise ValueError((expected, got["state"]))


with tempfile.TemporaryDirectory() as tmp:
    os.umask(0o077)
    harness.DATA = Path(tmp)
    harness.PORT = 18774
    for kind in ("admin", "voice"):
        (harness.DATA / (kind + ".token")).write_text(secrets.token_hex(32))
    exe = "/opt/pineacam/minicpm-go/minicpm-go"
    proc = subprocess.Popen([exe, str(harness.PORT)], cwd=tmp)
    try:
        time.sleep(0.45)
        assert proc.poll() is None
        job = harness.request("tasks", dict(op="add", kind="terminal", text="calc (2+3)*4"), True)
        assert job["state"] == "review"
        go(op="approve", id=job["id"])
        assert "20" in state(job["id"], "done")["output"]
        assert "20" not in harness.request("tasks", dict(op="get", id=job["id"]), True)["output"]
        j = go(op="add", kind="terminal", text="sample 4", delay=2)["id"]
        go(op="pause", id=j)
        time.sleep(2.3)
        assert state(j, "paused")
        go(op="resume", id=j)
        state(j, "running")
        harness.call("sessions", op="new", name="临时工作区")
        assert not go(op="list")["jobs"]
        assert harness.call("background")["jobs"][0]["id"] == j
        harness.call("sessions", op="switch", id=1)
        go(op="cancel", id=j)
        time.sleep(0.72)
        state(j, "cancelled")
        marker = harness.call("note", text="isolated-test")
        assert any(e["text"] == "isolated-test" for e in harness.call("search")["matches"])
        k = harness.request("apps", dict(op="gesture", preset="mode"), True)["id"]
        assert state(k, "review")
        go(op="cancel", id=k)
        print(
            "PASS installed terminal approval, hidden output, progress, pause, resume, cancel, cross-session queue, search and gesture denial"
        )
    finally:
        proc.terminate()
        proc.wait(4)
