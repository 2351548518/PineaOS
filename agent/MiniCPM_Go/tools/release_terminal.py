"""Atomic replacement of the agent and the per-connection terminal runner.
Place in the board's private QA directory beside the pinned chat63 tools.
"""

import fcntl
import io
import json
import os
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "chat63"))
import release_chat as prev

v = prev.v
runner = Path("/opt/pineacam/agentshell/bin/runner")
agent = prev.r.B / "go-agent"
paths = {runner: ROOT / "build/runner", agent: ROOT / "build/worker53"}
backup = ROOT / "before66.zip"
pin = backup.with_suffix(".sha256")


def read(p):
    assert p in paths and p.resolve(strict=True) == p
    v.secure(p.parent)
    st = v.secure(p).stat()
    assert (
        p.is_file()
        and st.st_nlink == 1
        and st.st_uid == st.st_gid == 0
        and st.st_mode & 0o7777 == 0o755
    )
    return p.read_bytes()


def current():
    return {p: read(p) for p in paths}


def staged():
    data = {p: v.executable(v.secure(src)) for p, src in paths.items()}
    assert all(
        0 < len(blob) < 8000000 and blob == paths[p].read_bytes() for p, blob in data.items()
    )
    return data


def verify(plan):
    for service in (v.UNIT, "pineadesk.service", "pinea-network.service", "minicpm-shell.socket"):
        assert v.system("is-active", service) == "active"
    assert (Path("/proc") / v.BOARD.read_text().split()[0] / "exe").samefile(prev.r.FRONT)
    hashes = prev.hashes(current())
    state = next((s for s in ("before", "after") if hashes == plan[s]), None)
    assert state, "mixed installation"
    print(state, hashes[str(agent)], hashes[str(runner)])
    return state


def save():
    assert not os.path.lexists(backup) and not os.path.lexists(pin)
    orig = current()
    plan = {"before": prev.hashes(orig), "after": prev.hashes(staged())}
    assert plan["before"] != plan["after"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("plan.json", json.dumps(plan, sort_keys=True))
        for k, value in orig.items():
            z.writestr(str(k.relative_to("/")), value)
    v.atomic(backup, buf.getvalue(), 0o600)
    v.atomic(pin, v.sha(buf.getvalue()).encode(), 0o600)


def load():
    raw = v.secure(backup).read_bytes()
    assert v.sha(raw) == v.secure(pin).read_text().strip()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        orig = {p: z.read(str(p.relative_to("/"))) for p in paths}
        plan = json.loads(z.read("plan.json"))
    assert prev.hashes(orig) == plan["before"]
    return plan, orig


def switch(plan, target, blobs):
    assert prev.hashes(blobs) == plan[target]
    with prev.maintenance():
        home = v.idle()
        prev.old.quiet(home)
        prev.r.last.disallow_pending()
        start = current()
        for p, h in prev.hashes(start).items():
            assert h in (plan["before"][p], plan["after"][p])
        if target == "after":
            assert verify(plan) == "before"
        try:
            for p in list(paths) if target == "after" else list(reversed(paths)):
                if start[p] == blobs[p]:
                    continue

                def guard():
                    prev.old.quiet(home)
                    assert read(p) == start[p]

                v.atomic(p, blobs[p], 0o755, guard)
            assert verify(plan) == target
        except BaseException:
            for p in reversed(paths):
                if start[p] != blobs[p] and read(p) == blobs[p]:
                    v.atomic(p, start[p], 0o755)
            assert current() == start
            raise


if __name__ == "__main__":
    assert __debug__ and sys.flags.isolated and os.geteuid() == 0
    os.umask(0o077)
    v.secure(ROOT)
    with (prev.HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "backup":
            save()
        plan, orig = load()
        if cmd in ("backup", "verify"):
            verify(plan)
        elif cmd == "install":
            switch(plan, "after", staged())
        elif cmd == "restore":
            switch(plan, "before", orig)
        else:
            raise SystemExit("backup, verify, install or restore")
