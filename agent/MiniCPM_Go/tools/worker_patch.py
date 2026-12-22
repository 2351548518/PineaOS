"""Board-only update of the per-job worker after the verified chat63 release."""

import fcntl
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import release_chat as rel

v = rel.v
WORKER = rel.r.B / "go-agent"
PATCH = HERE / "patch1"
MANIFEST = PATCH / "plan.json"


def apply(cmd):
    plan, _ = rel.info()
    before = plan["after"]
    data = v.executable(HERE / "build/worker53")
    new = v.executable(PATCH / "build/worker53")
    key = str(WORKER)
    assert v.sha(data) == before[key] and new != data
    after = dict(before)
    after[key] = v.sha(new)
    pinned = dict(scope=plan["scope"], before=before, after=after)
    if cmd == "prepare":
        assert not os.path.lexists(MANIFEST)
        rel.verify(plan, True)
        v.atomic(MANIFEST, json.dumps(pinned, sort_keys=True).encode(), 0o600)
    assert json.loads(v.secure(MANIFEST).read_bytes()) == pinned
    if cmd in ("install", "undo"):
        forward = cmd == "install"
        with rel.maintenance():
            current = rel.hashes(rel.snapshot(plan["scope"]))
            source, target = (before, after) if forward else (after, before)
            if current != target:
                assert current == source
                rel.verify(pinned, not forward)
                home = v.idle()
                rel.r.last.disallow_pending()

                def guard():
                    rel.old.quiet(home)
                    assert v.sha(rel.read(WORKER)) == source[key]

                try:
                    v.atomic(WORKER, new if forward else data, 0o755, guard)
                    rel.verify(pinned, forward)
                except BaseException:
                    if forward and v.sha(rel.read(WORKER)) == after[key]:
                        v.atomic(WORKER, data, 0o755)
                    raise
    elif cmd not in ("prepare", "verify"):
        raise SystemExit("prepare, install, undo, verify")
    patched = v.sha(rel.read(WORKER)) == after[key]
    if cmd in ("install", "undo"):
        assert patched == (cmd == "install")
    rel.verify(pinned, patched)
    print(
        "verified",
        len(before),
        "files",
        "patch1" if patched else "initial 63",
        "worker",
        after[key] if patched else before[key],
    )


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    v.secure(HERE)
    v.secure(PATCH)
    with (HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        apply(sys.argv[1])
