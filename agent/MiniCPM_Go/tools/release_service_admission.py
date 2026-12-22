"""Upgrade only the worker scheduler. The v26 unit remains pinned."""

import sys, os, tempfile, re, fcntl
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests"), str(ROOT.parents[1] / "desk/tools")]
import release_service_limits as prev

v = prev.v
OLD = prev.NEW
NEW = ("4eba1cf4d785d2c38a138598589ee40f314974e57e840d15439b8b25feb81de2", OLD[1])


def saved(name):
    assert re.fullmatch("budget27-[a-z0-9_]{8}", name)
    d = v.secure(v.secure(v.BACKUP) / name)
    assert not d.stat().st_mode & 0o077
    old = v.executable(d / v.LIVE.name)
    assert v.sha(old) == OLD[0]
    return old


def change(src, dest):
    from verify_buddy import maintenance

    with maintenance():
        v.swap(src, dest)
        try:
            pid = v.healthy(v.sha(dest))
            prev.verify_process(pid)
            assert prev.fingerprints(prev.current()) == (v.sha(dest), OLD[1])
        except BaseException:
            if v.sha(v.executable(v.LIVE)) == v.sha(dest):
                v.swap(dest, src)
            raise


def main(args):
    pair = prev.current()
    dig = prev.fingerprints(pair)
    assert dig in (OLD, NEW)
    prev.verify_process(v.healthy(dig[0]))
    if len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        old = saved(args[1])
        assert dig == NEW
        print("verified snapshot", args[1])
        if args[0] == "--idle-restore":
            change(pair[0], old)
        return
    assert args in (["--smoke"], ["--check"], ["--idle-install"])
    candidate = prev.read(v.BUILD, ROOT / v.UNIT)
    assert prev.fingerprints(candidate) == NEW
    if args == ["--check"]:
        return
    if args == ["--smoke"]:
        import unit_service_limits

        prev.NEW = NEW
        unit_service_limits.main()
        return
    assert dig == OLD
    assert not v.secure(v.BACKUP).stat().st_mode & 0o077
    d = Path(tempfile.mkdtemp(dir=v.BACKUP, prefix="budget27-"))
    v.atomic(d / v.LIVE.name, pair[0], 0o600)
    assert saved(d.name) == pair[0]
    print("snapshot", d.name, flush=True)
    change(pair[0], candidate[0])


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    os.umask(0o077)
    with open("/run/minicpm-service26.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main(sys.argv[1:])
