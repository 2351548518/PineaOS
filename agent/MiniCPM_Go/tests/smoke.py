"""Black-box board test. Uses isolated state, loopback, no camera/audio or external API."""

import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import bridge54
import harness
import live

port = 18769


def send(route, token, params, expected=200):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        c.request("POST", "/v1/" + route, json.dumps(params).encode(), {"X-Go-Token": token})
        res = c.getresponse()
        data = json.loads(res.read())
        assert res.status == expected, (route, expected, res.status, data)
        return data
    finally:
        c.close()


with tempfile.TemporaryDirectory() as tmp:
    voice, admin = secrets.token_hex(32), secrets.token_hex(32)
    for role, token in (("voice", voice), ("admin", admin)):
        Path(tmp, role + ".token").write_text(token)
    exe = ROOT / "native" / ("minicpm-go" if len(sys.argv) < 2 else sys.argv[1])

    def launch():
        proc = subprocess.Popen([str(exe), str(port)], cwd=tmp)
        try:
            for _ in range(40):
                try:
                    send("home", "invalid", {}, 403)
                    return proc
                except ConnectionRefusedError:
                    time.sleep(0.05)
                    if proc.poll() is not None:
                        raise
            raise RuntimeError("service did not start")
        except BaseException:
            proc.terminate()
            proc.wait(5)
            raise

    def go(endpoint, **kw):
        return send(endpoint, admin, kw)

    def tool(endpoint, **kw):
        return send(endpoint, voice, kw)

    proc = launch()
    try:
        assert go("home")["key"] == "no"
        send("tasks", admin, dict(op="add", kind="chat", text="hello"), 400)
        for name in (
            "../etc/passwd",
            "/root/x.md",
            "foo/../x.md",
            ".go.db",
            "a\\x.txt",
            "x.sh",
            "a\u0000.txt",
        ):
            send("files", voice, dict(op="create", name=name, text="hello"), 400)
        for op in ("create", "append"):
            req = tool("files", op=op, name="实验.md", text="松果")
            assert go("timeline")["jobs"][0]["state"] == "review"
            go("tasks", op="approve", id=req["id"])
            send("tasks", admin, dict(op="approve", id=req["id"]), 400)
        assert tool("files", op="read", name="实验.md")["text"] == "松果\n松果"
        send("files", voice, dict(op="save", name="实验.md", text="no"), 400)
        go("files", op="save", name="实验.md", text="hello", original="松果\n松果")
        go("files", op="rename", name="实验.md", to="demo.txt")
        assert go("files", name="demo")["files"][0]["size"] == "5"
        tool("sessions", op="new", name="隔离测试")
        assert not go("files")["files"]
        tool("note", text="板端记录")
        assert tool("history", query="记录")["events"][0]["kind"] == "note"
        go("sessions", op="switch", id=1)
        assert go("files")["files"]
        send("apps", voice, dict(op="open", app="unknown"), 400)
        appid = tool("apps", op="open", app="camera")["id"]
        send("tasks", voice, dict(op="approve", id=appid, app="camera"), 400)
        assert not any(a["id"].startswith("map_") for a in go("apps")["apps"])

        def action(op, arg="", text="", confirmed=False):
            return bridge54.handle(
                dict(
                    sid=str(go("timeline")["session"]["id"]),
                    op=op,
                    arg=arg,
                    text=text,
                    confirmed=confirmed,
                    photo="",
                ),
                go,
            )

        assert action("ws.sessions")["rows"] and action("ws.files")["rows"]
        review = action("ws.task", str(appid))
        permit = next(row for row in review["rows"] if row["op"] == "ws.approve")
        assert permit["confirm"]
        # Inspect the handoff packet only. No desktop socket is attached.
        assert action(permit["op"], permit["arg"], confirmed=True) == {"launch": "camera"}
        print("PASS auth, validation, isolated workspaces, files, app handoff (dry run)")
        pc = tool("tasks", op="add", kind="pc", text="files")["id"]
        assert go("pc")["jobs"][0]["id"] == pc
        send("pc", voice, {}, 400)
        go("pc", op="finish", id=pc, output="ok")
        item = tool("tasks", op="add", kind="reminder", delay=2, text="提醒")
        repeat = tool("tasks", op="add", kind="reminder", period=75, text="重复")
        assert repeat["state"] == "review"
        go("tasks", op="approve", id=repeat["id"])
        for kind in ("status", "inventory", "export"):
            tool("tasks", op="add", kind=kind)
        proc.terminate()
        proc.wait(5)
        proc = launch()
        time.sleep(3.3)
        jobs = go("tasks")["jobs"]
        assert len([j for j in jobs if j["state"] == "done"]) == 9, jobs
        assert jobs[0]["period"] == "75" and jobs[0]["state"] == "queued"
        tool("tasks", op="cancel", id=jobs[0]["id"])
        assert len(go("files")["files"]) == 2
        go("files", op="archive", name="demo.txt")
        assert len(go("files")["files"]) == 1
        print("PASS reminders, approvals, PC queue, scheduler, persistence, cancellation, export")
        harness.PORT = port
        harness.DATA = Path(tmp)
        actor = harness.Harness(1)
        for cid in ("a", "a", "b"):
            assert "error" not in actor.invoke(
                cid, "go_note", dict(utterance="写测试", text="测试内容")
            )
        assert len([e for e in go("timeline")["events"] if e["kind"] == "note"]) == 1
        assert "error" in actor.invoke(
            "c", "go_files", dict(op="create", name="no.txt", text="x", admin=True)
        )
        pending = actor.invoke("d", "go_files", dict(op="create", name="plan.md", text="one"))
        assert "id" in pending and not Path(tmp, "files/1/plan.md").exists()
        go("tasks", op="approve", id=pending["id"])
        assert "done" in next(actor.updates()) and Path(tmp, "files/1/plan.md").read_text() == "one"
        actor.end_turn("完成")
        go("sessions", op="fork", name="分支")
        assert go("timeline")["events"][0]["text"] == "完成"
        assert not go("files")["files"] and not go("tasks")["jobs"]
        assert "error" in actor.invoke("stale", "go_note", dict(text="跨会话"))
        send("tasks", admin, dict(op="get", id=pending["id"]), 400)
        action("ws.note", text="板")
        assert go("timeline")["events"][0]["text"] == "板"
        go("files", op="create", name="A.md", text="测试正文")
        assert tool("files", op="search", text="正文")["matches"][0]["name"] == "A.md"
        rename = tool("files", op="rename", name="A.md", to="B.md")
        assert go("files")["files"][0]["name"] == "A.md"
        go("tasks", op="approve", id=rename["id"])
        req = tool("files", op="archive", name="B.md")
        go("tasks", op="cancel", id=req["id"])
        assert go("files")["files"][0]["name"] == "B.md"
        print("PASS native UI data, search, rename and declined archive")
        row = action("ws.filename", text="A-new.md")["rows"][0]
        created = action(row["op"], row["arg"], "test-123", True)
        assert go("files", op="read", name="A-new.md")["text"] == "test-123"
        row = next(r for r in created["rows"] if r["op"] == "ws.append")
        updated = action(row["op"], row["arg"], "next", True)
        assert go("files", op="read", name="A-new.md")["text"].endswith("next")
        row = next(r for r in updated["rows"] if r["op"] == "ws.archive")
        action(row["op"], row["arg"], confirmed=True)
        assert not go("files", name="A-new")["files"]
        current = go("timeline")["session"]["id"]
        import productivity54 as productivity

        productivity.STATE = Path(tmp)
        agent = harness.Harness(current)
        assert agent.invoke("plan1", "go_plan", dict(op="goal", text="sample"))["goal"] == "sample"
        assert agent.invoke("plan2", "go_plan", dict(op="add", text="demo"))["total"] == 1
        assert go("search")["matches"]
        assert "jobs" in go("background")
        send("background", voice, {}, 400)
        send("search", voice, {}, 400)
        print(
            "PASS workspace data adapter, voice planning, private background queue & global search"
        )
        import wave

        with wave.open(str(ROOT / "app/voice.wav")) as f:
            assert f.getparams()[:3] == (1, 2, 16000)
        assert len(live.encode_pcm(bytes(32000))) == 64000
        print(
            "PASS shared harness, idempotent tools, review with feedback, session fork, stale input & audio format"
        )
        print(
            exe.name,
            [
                line
                for line in Path(f"/proc/{proc.pid}/status").read_text().splitlines()
                if line.startswith(("VmRSS:", "VmHWM:"))
            ],
        )
    finally:
        proc.terminate()
        proc.wait(5)
