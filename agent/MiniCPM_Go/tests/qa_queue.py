"""End-to-end HTTP queue checks against a private native server.

runuser -u minicpm-go -- /usr/local/bin/python3 -IBu \
  /run/minicpm-native48-tests/qa_queue.py /opt/pineacam/minicpm-go/minicpm-go

No installed-service requests, credentials, UI, cloud calls or queue mutations
through SQLite. All state transitions are driven by the real server and workers.
"""

from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def ms(start):
    return round((time.monotonic() - start) * 1000, 2)


class Queue:
    def __init__(self, executable, root):
        self.executable = executable
        self.root = root
        self.workspace = root / "files/1"
        self.admin = secrets.token_hex(32)
        self.voice = secrets.token_hex(32)
        for name, value in (("admin.token", self.admin), ("voice.token", self.voice)):
            with (root / name).open("x", encoding="ascii") as output:
                output.write(value)
        self.proc = None
        self.port = None
        self.timings = {}
        self.requests = 0

    def start(self, phase):
        check(not self.proc and not (self.root / "map.key").exists(), "unexpected test environment")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserve:
            reserve.bind(("127.0.0.1", 0))
            self.port = reserve.getsockname()[1]
        check(self.port != 18766, "refusing production port")
        start = time.monotonic()
        self.proc = subprocess.Popen(
            [self.executable, str(self.port)],
            cwd=self.root,
            env={
                "HOME": str(self.root),
                "TMPDIR": str(self.root),
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        while True:
            check(self.proc.poll() is None, "test server exited before readiness")
            try:
                state = self.api("background")
                break
            except ConnectionRefusedError:
                check(ms(start) < 6000, "test server readiness timeout")
                time.sleep(0.025)
        check(str(state["pid"]) == str(self.proc.pid), "unexpected server identity")
        self.timings[phase] = ms(start)

    def stop(self):
        if not self.proc:
            return
        child, self.proc = self.proc, None
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                # Only this test's private process group, never the installed unit.
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait(timeout=3)
                raise AssertionError("test service failed to stop cleanly")
        check(child.returncode == 0, "native server exit " + str(child.returncode))

    def api(self, route, expected=200, **body):
        check(self.proc is not None and self.proc.poll() is None, "test server no longer running")
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(
                "POST",
                "/v1/" + route,
                json.dumps(body, ensure_ascii=False).encode("utf8"),
                {"Content-Type": "application/json", "X-Go-Token": self.admin},
            )
            response = conn.getresponse()
            payload = response.read(262145)
            self.requests += 1
            check(
                response.status == expected,
                f"{route} {body.get('op', '')} HTTP {response.status}, expected {expected}",
            )
            check(len(payload) <= 262144, "oversized response")
            data = json.loads(payload)
            check(
                isinstance(data, dict) and ("error" in data) == (expected != 200),
                "invalid API result",
            )
            return data
        finally:
            conn.close()

    def local(self, command):
        response = self.api("agent", op="local", text=command)
        check(response["state"] == "queued", "local command not queued")
        return int(response["id"])

    def terminal(self, command):
        response = self.api("tasks", op="add", kind="terminal", text=command)
        check(response["state"] == "queued", "terminal command not queued")
        return int(response["id"])

    def wait(self, jid, want="done", *, checkpoint=False, timeout=15):
        start = time.monotonic()
        while True:
            job = self.api("tasks", op="get", id=jid)
            check(int(job["id"]) == jid and int(job["sid"]) == 1, "unexpected job or workspace")
            state = job["state"]
            if state == want and (not checkpoint or job["output"]):
                return job
            check(
                state not in ("failed", "cancelled", "done"),
                f"job {jid} reached {state}, expected {want}",
            )
            check(
                time.monotonic() - start < timeout, f"job {jid} still {state} after {ms(start)}ms"
            )
            time.sleep(0.035)

    def steps(self, jid, tools):
        rows = self.api("agent", op="log", id=jid)["steps"]
        check(len(rows) == len(tools), f"job {jid} got {len(rows)} receipts, expected {len(tools)}")
        for index, (row, op) in enumerate(zip(reversed(rows), tools), 1):
            check(
                (int(row["job"]), int(row["seq"]), int(row["ord"]), row["tool"], row["state"])
                == (jid, index, 1, op, "done"),
                f"job {jid} bad receipt at step {index}",
            )
            check(int(row["elapsed"]) >= 0 and int(row["ts"]) > 0, "missing timing metadata")
        return rows

    def read_only(self):
        check(self.proc is None, "persistent state must be inspected with server stopped")
        return sqlite3.connect((self.root / "go.db").as_uri() + "?mode=ro", uri=True)

    def run(self):
        overall = time.monotonic()
        self.start("startup")
        start = time.monotonic()
        local = self.local(
            "创建 qa.txt first然后追加 qa.txt second然后读取 qa.txt然后执行 wc -c qa.txt然后核对 12"
        )
        self.timings["local_submit"] = ms(start)
        job = self.wait(local)
        self.timings["local_done"] = ms(start)
        check(job["verify"] == "4" and job["model"] == "Local", "incorrect local execution lane")
        self.steps(local, ["create", "append", "read", "exec", "check"])
        check(
            (self.workspace / "qa.txt").read_bytes() == b"first\nsecond", "bad local side effects"
        )

        start = time.monotonic()
        color = self.local("询问 选择颜色然后新建 color.txt $answer然后读取 color.txt然后核对 蓝色")
        paused = self.wait(color, "paused")
        self.timings["pause"] = ms(start)
        check(
            "选择颜色" in paused["output"] and not (self.workspace / "color.txt").exists(),
            "question failed to suspend execution",
        )
        self.steps(color, ["ask"])
        start = time.monotonic()
        self.api("agent", op="reply", id=color, text="蓝色")
        self.api("agent", expected=400, op="reply", id=color, text="重复回答")
        self.wait(color)
        self.timings["reply_to_done"] = ms(start)
        self.steps(color, ["ask", "create", "read", "check"])
        check(
            (self.workspace / "color.txt").read_text("utf8") == "蓝色", "answer lost or overwritten"
        )

        start = time.monotonic()
        cancel = self.local("等待 2然后新建 cancelled.txt never")
        self.wait(cancel, "queued", checkpoint=True)
        self.api("tasks", op="cancel", id=cancel)
        self.wait(cancel, "cancelled")
        self.timings["wait_then_cancel"] = ms(start)
        self.steps(cancel, ["wait"])

        start = time.monotonic()
        running = self.terminal("sample 8")
        self.wait(running, "running", checkpoint=True)
        self.api("tasks", op="cancel", id=running)
        self.wait(running, "cancelled")
        self.timings["active_terminal_cancel"] = ms(start)

        start = time.monotonic()
        resume = self.local(
            "创建 resume.txt start然后追加 resume.txt once然后等待 4然后追加 resume.txt resumed然后读取 resume.txt"
        )
        waiting = self.wait(resume, "queued", checkpoint=True)
        self.timings["wait_checkpoint"] = ms(start)
        due = int(waiting["due"])
        before = self.steps(resume, ["create", "append", "wait"])
        stop = time.monotonic()
        self.stop()
        self.timings["stop_while_waiting"] = ms(stop)
        check(time.time() < due, "job was not waiting when stopped")
        with closing(self.read_only()) as db:
            row = db.execute(
                "SELECT j.state,r.cursor,j.due FROM jobs j JOIN agent_resume r ON j.id=r.job "
                "WHERE j.id=? AND j.sid=1 AND r.sid=1",
                (resume,),
            ).fetchone()
            check(row == ("queued", 3, due), "SQLite checkpoint incomplete")
            check(
                not db.execute("SELECT 1 FROM agent_resume WHERE job=?", (cancel,)).fetchone(),
                "cancelled cursor persisted",
            )
        check(
            (self.workspace / "resume.txt").read_bytes() == b"start\nonce",
            "unexpected pre-restart effects",
        )
        self.start("restart")
        check(
            self.steps(resume, ["create", "append", "wait"]) == before,
            "restart changed existing receipts",
        )

        terminal_start = time.monotonic()
        terminal = self.terminal("calc 3*4")
        result = self.wait(terminal)
        self.timings["terminal_done"] = ms(terminal_start)
        check(
            result["kind"] == "terminal" and result["output"] == "12",
            "native terminal output mismatch",
        )
        self.wait(resume, timeout=17)
        self.timings["wait_and_restart_to_done"] = ms(start)
        check(int(time.time()) >= due, "resumed before due time")
        rows = self.steps(resume, ["create", "append", "wait", "append", "read"])
        check(rows[-3:] == before, "completed steps were replayed")
        check(
            (self.workspace / "resume.txt").read_bytes() == b"start\nonce\nresumed",
            "lost or repeated append",
        )
        self.wait(cancel, "cancelled")
        self.wait(running, "cancelled")
        check(not (self.workspace / "cancelled.txt").exists(), "cancelled job produced a file")
        all_rows = self.api("agent", op="log")["steps"]
        check(
            len(all_rows) == 15
            and {int(r["job"]) for r in all_rows} == {local, color, cancel, resume},
            "unexpected aggregate history",
        )
        self.stop()
        with closing(self.read_only()) as db:
            check(
                db.execute("PRAGMA quick_check").fetchone() == ("ok",), "database integrity failure"
            )
            check(
                db.execute("SELECT count(*) FROM agent_resume").fetchone() == (0,),
                "stale agent cursors",
            )
            check(
                dict(db.execute("SELECT state,count(*) FROM jobs GROUP BY state"))
                == {"cancelled": 2, "done": 4},
                "unexpected persisted state counts",
            )
        self.timings["total"] = ms(overall)
        return dict(
            ok=True,
            http_requests=self.requests,
            done=4,
            cancelled=2,
            steps=len(all_rows),
            resumed_without_replay=True,
            elapsed_ms=self.timings,
        )


def main():
    check(len(sys.argv) == 2, "usage: qa_queue.py /absolute/path/to/minicpm-go")
    check(os.geteuid() != 0, "run as the unprivileged test account")
    executable = Path(sys.argv[1]).resolve(strict=True)
    check(executable.is_file() and os.access(executable, os.X_OK), "service executable required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="minicpm-native-queue-") as folder:
        fixture = Queue(str(executable), Path(folder).resolve())
        try:
            report = fixture.run()
        finally:
            fixture.stop()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
