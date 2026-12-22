"""Isolated Linux regression for the native loopback service.

python3 -IBu tests/service_health.py --baseline /opt/pineacam/minicpm-go/minicpm-go
python3 -IBu tests/service_health.py native/minicpm-go

Uses a new private directory and fresh synthetic credentials. Never opens a
production database or starts a model job. Fault injection touches the test
schema only. No cameras, microphones or external network access.
"""

from contextlib import closing, contextmanager
from pathlib import Path
import http.client
import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time


def exercise(exe, root):
    def check(label, ok):
        print("PASS" if ok else "FAIL", label, flush=True)
        if not ok:
            failures.append(label)

    failures = []
    token = secrets.token_hex(32)
    (root / "admin.token").write_text(token)
    (root / "voice.token").write_text(secrets.token_hex(32))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    args = (str(exe), str(port))
    opts = dict(
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin"},
    )

    def post(path, **params):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as client:
            client.request("POST", "/v1/" + path, json.dumps(params), {"X-Go-Token": token})
            res = client.getresponse()
            assert res.status == 200, res.status
            return json.loads(res.read())

    @contextmanager
    def launched():
        proc = subprocess.Popen(args, **opts)
        try:
            until = time.monotonic() + 5
            while proc.poll() is None and time.monotonic() < until:
                try:
                    assert post("home")["key"] == "no"
                    break
                except ConnectionRefusedError:
                    time.sleep(0.05)
            else:
                raise AssertionError("isolated daemon failed to start")
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise

    def seed(db, idx, model="MiniCPM-OCR-1.0", state="running"):
        # No scheduled task can become due during this test.
        db.execute(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts) "
            "VALUES(?,1,'chat','test',?,?,?,0,0)",
            (idx, model, state, int(time.time()) + 86400),
        )

    def status(db, idx):
        return db.execute("SELECT state FROM jobs WHERE id=?", (idx,)).fetchone()[0]

    with launched() as proc:
        proc.send_signal(signal.SIGTERM)
        check("normal SIGTERM exits successfully", proc.wait(5) == 0)
    with closing(sqlite3.connect(root / "go.db", timeout=2)) as db:
        with db:
            seed(db, 10)
            seed(db, 11, "VoxCPM2")
            seed(db, 12, "VoxCPM2", "done")
            seed(db, 13, state="queued")
            seed(db, 14)
            seed(db, 15)
            seed(db, 16, "MiniCPM5-2B")
            seed(db, 17, state="paused")
            seed(db, 18, state="queued")
            seed(db, 19, state="queued")
        for name in (
            "image-10",
            "audio-11.part",
            "audio-12.wav",
            "image-13",
            "sentinel",
            "image-16",
            "image-17",
            "image-18",
            "image-20",
        ):
            (root / name).write_text("synthetic")
        (root / "image-14").symlink_to("sentinel")
        os.link(root / "sentinel", root / "image-15")
        (root / "image-19").symlink_to("sentinel")
        with launched() as proc:
            check("running jobs fail on recovery", all(status(db, i) == "failed" for i in (10, 11)))
            check("interrupted visual input removed", not (root / "image-10").exists())
            check("interrupted TTS temporary removed", not (root / "audio-11.part").exists())
            check(
                "completed results and unrelated files retained",
                all(
                    (root / name).read_text() == "synthetic"
                    for name in (
                        "audio-12.wav",
                        "image-13",
                        "image-14",
                        "image-15",
                        "sentinel",
                        "image-16",
                        "image-17",
                        "image-20",
                    )
                ),
            )
            check(
                "interruption visible in correct session",
                db.execute(
                    "SELECT count(*) FROM events WHERE sid=1 AND kind='error' AND text LIKE '#10 %'"
                ).fetchone()[0]
                == 1,
            )
            post("tasks", op="cancel", id=18)
            post("tasks", op="cancel", id=19)
            check(
                "cancel cleans only private regular input",
                not (root / "image-18").exists()
                and (root / "image-19").is_symlink()
                and status(db, 18) == "cancelled"
                and status(db, 19) == "cancelled",
            )
            with db:
                seed(db, 21, "VoxCPM2")
            duplicate = subprocess.run(args, **opts, timeout=6)
            check(
                "second instance rejected before touching live state",
                duplicate.returncode != 0 and status(db, 21) == "running",
            )
            proc.send_signal(signal.SIGINT)
            check(
                "normal SIGINT joins and closes interrupted jobs",
                proc.wait(5) == 0 and status(db, 21) == "failed",
            )
        with launched() as proc:
            check(
                "local reminder still works",
                bool(post("tasks", op="add", kind="reminder", text="health test", delay=0)["id"]),
            )
            until = time.monotonic() + 4
            while not db.execute(
                "SELECT 1 FROM jobs WHERE kind='reminder' AND state='done'"
            ).fetchone():
                if time.monotonic() > until:
                    raise AssertionError("reminder did not run")
                time.sleep(0.05)
            with db:
                db.execute("ALTER TABLE jobs RENAME TO simulated_unavailable_jobs")
            check("scheduler failure reaches systemd as nonzero exit", proc.wait(5) == 1)
    return failures


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux" or len(sys.argv) not in (2, 3):
        raise SystemExit("Linux only: [--baseline] /path/to/minicpm-go")
    baseline = len(sys.argv) == 3
    if baseline and sys.argv[1] != "--baseline":
        raise SystemExit("unknown option")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="minicpm-go-qa25-") as tmp:
        failures = exercise(Path(sys.argv[-1]).resolve(strict=True), Path(tmp))
    print("baseline" if baseline else "candidate", "failed checks", len(failures), flush=True)
    if failures and not baseline:
        raise SystemExit(1)
