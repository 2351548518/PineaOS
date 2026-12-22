"""Paired-board offline service latency and scheduler regression.

As root on the board: python3 -IBu tests/runtime_limits.py native/minicpm-go
Both daemons run as minicpm-go with new credentials, queues and loopback ports.
No model jobs, real DB, production service requests or saved screen data.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import http.client
import json
import os
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

BIN = Path("/opt/pineacam/minicpm-go/minicpm-go")
PRODUCTION = Path("/var/lib/minicpm-go")
CLOCK = time.monotonic


def account():
    import pwd

    user = pwd.getpwnam("minicpm-go")
    assert user.pw_uid > 0 and user.pw_gid > 0
    return user


def private_root(root):
    root = Path(root).absolute()
    if not __debug__ or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("A fresh physical directory is required")
    if root == PRODUCTION or PRODUCTION in root.parents or root.samefile(PRODUCTION):
        raise ValueError("Refusing the service data directory")
    return root


def prepare(root):
    """Give an empty temporary directory to the service UID. Return (port, token)."""
    root = private_root(root)
    user = account()
    assert not any(root.iterdir())
    root.chmod(0o700)
    token = secrets.token_hex(32)
    for name, value in (("admin.token", token), ("voice.token", secrets.token_hex(32))):
        f = root / name
        with f.open("x", encoding="ascii") as fp:
            fp.write(value)
            os.fchmod(fp.fileno(), 0o600)
            os.fchown(fp.fileno(), user.pw_uid, user.pw_gid)
    os.chown(root, user.pw_uid, user.pw_gid)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    assert port not in (18765, 18766)
    return port, token


def post(port, token, path, **params):
    """POST an API operation, without the /v1/ prefix, to a temporary instance."""
    assert __debug__ and port not in (18765, 18766) and port > 1024
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3.3)) as c:
        c.request("POST", "/v1/" + path, json.dumps(params), {"X-Go-Token": token})
        r = c.getresponse()
        assert r.status == 200, (path, r.status)
        return json.loads(r.read())


def exercise(root, port, token, *, candidate=True):
    """Probe an already launched temporary service. Caller owns its lifetime."""
    root = private_root(root)
    assert root.stat().st_uid == account().pw_uid and not root.stat().st_mode & 0o077
    assert not (root / "map.key").exists()
    assert not (root / "admin.token").is_symlink()
    assert (root / "admin.token").read_text() == token
    deadline = CLOCK() + 5
    while True:
        try:
            assert post(port, token, "home")["key"] == "no"
            break
        except ConnectionRefusedError:
            if CLOCK() > deadline:
                raise
            time.sleep(0.05)
    dbfile = root / "go.db"
    assert dbfile.resolve(strict=True) == dbfile and dbfile.stat().st_nlink == 1
    assert dbfile.stat().st_uid == root.stat().st_uid

    def home_ms():
        start = CLOCK()
        assert post(port, token, "home")["key"] == "no"
        return round((CLOCK() - start) * 1000, 2)

    result = {"idle_home_ms": home_ms()}
    # Read the synthetic DB directly to observe actual completion independently
    # of any delay in the service's HTTP replies. Never issue a write here.
    with closing(sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
        assert not db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()
        # The daemon stores due times in integer seconds. Target ~800 ms away.
        time.sleep((0.18 - time.time()) % 1)
        jid = post(port, token, "tasks", op="add", kind="reminder", text="runtime26", delay=1)["id"]
        due, state = db.execute("SELECT due,state FROM jobs WHERE id=?", (jid,)).fetchone()
        due_clock = CLOCK() + due - time.time()
        assert state == "queued" and due_clock - CLOCK() > 0.35
        completed = None
        with ThreadPoolExecutor(max_workers=1) as pool:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4) as slow:
                start = CLOCK()
                # A normal loopback client pauses between two bytes of JSON.
                slow.sendall(
                    (
                        "POST /v1/home HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                        "Content-Length: 2\r\nX-Go-Token: " + token + "\r\n\r\n{"
                    ).encode("ascii")
                )
                time.sleep(0.10)
                other = pool.submit(home_ms)
                while CLOCK() - start < 3.4:
                    if completed is None:
                        state = db.execute("SELECT state FROM jobs WHERE id=?", (jid,)).fetchone()[
                            0
                        ]
                        if state == "done":
                            completed = CLOCK()
                    if completed is not None and other.done():
                        break
                    time.sleep(0.015)
            result["held_ms"] = round((CLOCK() - start) * 1000, 1)
            result["concurrent_home_ms"] = other.result(timeout=1)
        assert completed is not None, "local reminder did not complete in time"
        result["reminder_late_ms"] = round((completed - due_clock) * 1000, 1)
        assert result["held_ms"] < 4000
    if candidate:
        begin = CLOCK()
        job = post(port, token, "tasks", op="add", kind="terminal", text="calc 6*7")
        assert job["state"] == "queued"
        while CLOCK() - begin < 8:
            row = post(port, token, "tasks", op="get", id=job["id"])
            if row["state"] not in ("queued", "running"):
                break
            time.sleep(0.06)
        assert row["state"] == "done" and row["output"].strip() == "42", ("calc", row["state"])
        result["calc_ms"] = round(1000 * (CLOCK() - begin), 1)
        result["calc"] = 42
        assert result["concurrent_home_ms"] < 1200 and result["reminder_late_ms"] < 900, result
    return result


def limits():
    import resource

    for name, value in (("AS", 160 * 1024**2), ("NPROC", 10), ("NOFILE", 128), ("CORE", 0)):
        resource.setrlimit(getattr(resource, "RLIMIT_" + name), (value, value))


def exercise_binary(exe, root, candidate):
    root.mkdir(mode=0o700)
    port, token = prepare(root)
    user = account()
    proc = subprocess.Popen(
        [str(exe), str(port)],
        cwd=root,
        env={"PATH": "/usr/bin:/bin"},
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        umask=0o077,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=limits,
        start_new_session=True,
    )
    try:
        result = exercise(root, port, token, candidate=candidate)
        assert proc.poll() is None
        proc.terminate()
        assert proc.wait(5) == 0
        return result
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(4)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


def main(args):
    if not __debug__ or len(args) != 1 or sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit(
            "Use as root on the paired board: tests/runtime_limits.py native/minicpm-go"
        )
    os.umask(0o077)
    src = Path(args[0]).resolve(strict=True)
    base = Path("/opt/pineacam")
    for p in (src, BIN, base):
        assert p.resolve(strict=True) == p and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022
    assert src.is_file() and BIN.is_file() and not src.samefile(BIN)
    with tempfile.TemporaryDirectory(dir=base, prefix=".runtime26-") as tmp:
        work = Path(tmp)
        new = work / "candidate.elf"
        shutil.copyfile(src, new)
        new.chmod(0o755)
        work.chmod(0o755)
        for label, exe in (("baseline", BIN), ("candidate", new)):
            stats = exercise_binary(exe, work / label, label == "candidate")
            print(label, json.dumps(stats, sort_keys=True), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
