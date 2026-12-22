"""Paired board only. Install just the tested service ELF at an idle desktop.

The --check action prints hashes. Supply both hashes to --idle-install.
No keys, user job contents, app files or systemd configuration are copied.
"""

from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "native" / "minicpm-go"
LIVE = Path("/opt/pineacam/minicpm-go/minicpm-go")
UNIT = "minicpm-go.service"
DATA = Path("/var/lib/minicpm-go")
BACKUP = Path("/root/minicpm-go-rollback")
BOARD = Path("/run/pineadesk/state")
PAIR = (
    "cdae32ebce6b9cccbb530283d62fe73deaa9ced720788e2584899b071ad856fe",
    "5c29280e8c841b1d890d6ee0d43eae6602dded7de58f3b378ddbbd1dbb15acbc",
)


def secure(path):
    assert path.resolve(strict=True) == path and path.stat().st_uid == 0
    assert not path.stat().st_mode & 0o022, path
    return path


def executable(path):
    assert secure(path).is_file() and path.stat().st_nlink == 1
    data = path.read_bytes()
    assert data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\0"
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data, mode, guard=None):
    assert not path.is_symlink()
    secure(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            os.fsync(temp.fileno())
            assert staged.read_bytes() == data
            if guard is not None:
                guard()
            os.replace(staged, path)
            fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            staged.unlink(missing_ok=True)


def system(*args):
    return subprocess.check_output(["systemctl", *args], text=True, timeout=15).strip()


def property_of(name):
    return system("show", UNIT, "-p", name, "--value")


def idle():
    desk = BOARD.read_text().strip()
    assert re.fullmatch(r"[1-9]\d* home", desk), "desktop busy"
    assert not Path("/maixapp/modelbest/run/busy").exists(), "media busy"
    for unit in ("minicpm-go-talk", "minicpm-go-gesture"):
        assert system("show", unit + ".service", "-p", "ActiveState", "--value") in (
            "inactive",
            "failed",
        )
    user = pwd.getpwnam("minicpm-go")
    assert DATA.resolve(strict=True) == DATA and DATA.stat().st_uid == user.pw_uid
    assert not DATA.stat().st_mode & 0o077
    assert (DATA / "go.db").is_file() and not (DATA / "go.db").is_symlink()
    # Run read-only SQLite under the service UID so that any WAL helper files
    # created by SQLite cannot become root-owned.
    check = """import sqlite3, time
db=sqlite3.connect('file:go.db?mode=ro', uri=True, timeout=3)
row=db.execute("SELECT 1 FROM jobs WHERE state='running' OR "
               "(state='queued' AND due<=?) LIMIT 1", (int(time.time())+60,)).fetchone()
db.close()
raise SystemExit(int(row is not None))"""
    state = subprocess.run(
        [sys.executable, "-IB", "-c", check],
        cwd=DATA,
        timeout=6,
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        umask=0o077,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert state.returncode == 0, "busy job queue or database unavailable"
    return desk


def healthy(digest):
    assert system("is-active", UNIT) == "active"
    pid = int(property_of("MainPID"))
    assert pid > 1 and Path("/proc", str(pid), "exe").samefile(LIVE)
    assert sha(executable(LIVE)) == digest
    # Require the public UI and refusal of unauthenticated control requests.
    for method, path, status in (("GET", "/", 200), ("POST", "/v1/home", 403)):
        with closing(http.client.HTTPConnection("127.0.0.1", 18766, timeout=2)) as client:
            client.request(method, path, b"{}" if method == "POST" else None)
            res = client.getresponse()
            assert res.status == status
            res.read()
    assert int(property_of("MainPID")) == pid
    return pid


def restart(digest):
    system("restart", UNIT)
    until = time.monotonic() + 6
    while True:
        try:
            pid = healthy(digest)
            time.sleep(0.55)
            assert healthy(digest) == pid
            return pid
        except (AssertionError, OSError, subprocess.CalledProcessError, http.client.HTTPException):
            if time.monotonic() >= until:
                raise
            time.sleep(0.2)


def swap(before, after):
    assert sha(before) != sha(after)
    token = idle()
    oldpid = healthy(sha(before))

    def guard():
        # Recheck after writing and syncing the replacement. A touch or
        # pending task while staging cancels the swap before the rename.
        assert idle() == token and healthy(sha(before)) == oldpid

    mode = LIVE.stat().st_mode & 0o777
    try:
        atomic(LIVE, after, mode, guard)
        pid = restart(sha(after))
        print("healthy service", pid, sha(after))
    except BaseException:
        if sha(executable(LIVE)) == sha(after):
            atomic(LIVE, before, mode)
            restart(sha(before))
        raise


def snapshot(name):
    assert re.fullmatch(r"service25-[a-z0-9_]{8}", name)
    folder = secure(secure(BACKUP) / name)
    assert not folder.stat().st_mode & 0o077
    before = executable(folder / "minicpm-go")
    after = executable(LIVE)
    manifest = json.loads(secure(folder / "release.json").read_text())
    assert manifest == dict(before=sha(before), after=sha(after))
    assert (sha(before), sha(after)) == PAIR
    return before, after


def main(args):
    if not __debug__ or os.getuid() != 0:
        raise SystemExit("root Linux session only, assertions required")
    os.umask(0o077)
    secure(LIVE.parent)
    assert secure(LIVE.parent / ".minicpm-go").is_file()
    assert property_of("WorkingDirectory") == str(DATA)
    assert property_of("User") == "minicpm-go"
    assert property_of("Restart") == "on-failure"
    if len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        before, after = snapshot(args[1])
        print("verified snapshot", args[1], sha(before), sha(after), flush=True)
        if args[0] == "--idle-restore":
            swap(after, before)
        return
    assert args == ["--check"] or (len(args) == 3 and args[0] == "--idle-install")
    secure(ROOT)
    secure(BUILD.parent)
    before, after = executable(LIVE), executable(BUILD)
    print("current", sha(before), "candidate", sha(after), flush=True)
    healthy(sha(before))
    idle()
    if args == ["--check"]:
        return
    assert tuple(args[1:]) == (sha(before), sha(after)) == PAIR
    BACKUP.mkdir(exist_ok=True, mode=0o700)
    assert not secure(BACKUP).stat().st_mode & 0o077
    folder = Path(tempfile.mkdtemp(dir=BACKUP, prefix="service25-"))
    atomic(folder / "minicpm-go", before, 0o600)
    atomic(
        folder / "release.json",
        json.dumps(dict(before=sha(before), after=sha(after))).encode(),
        0o600,
    )
    assert executable(folder / "minicpm-go") == before
    print("snapshot", folder.name, flush=True)
    swap(before, after)
    snapshot(folder.name)


if __name__ == "__main__":
    main(sys.argv[1:])
