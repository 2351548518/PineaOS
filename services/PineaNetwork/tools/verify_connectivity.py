"""Install or revert the incremental update, preserving the original 17-target backup."""

import fcntl, io, json, os, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import release_connectivity as base
from verify_buddy import maintenance

r, v, old = base.r, base.v, base.old
ARCHIVE = HERE / "increment61.zip"
PIN = ARCHIVE.with_suffix(".sha256")
TARGETS = {
    p: s
    for p, s in base.TARGETS.items()
    if p.name
    in (
        "pinea-network",
        "live.py",
        "live.cpython-313-aarch64-linux-gnu.so",
        "ambient_voice.py",
        "go-agent",
    )
}


def prep():
    assert not ARCHIVE.exists() and not PIN.exists()
    plan, _ = base.restore_info()
    assert base.snapshot() == plan["after"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for p in TARGETS:
            z.writestr(p.name, base.read(p))
        z.writestr("final.json", json.dumps(base.hashes(base.staged()), sort_keys=True))
    v.atomic(ARCHIVE, buf.getvalue(), 0o600)
    v.atomic(PIN, v.sha(buf.getvalue()).encode(), 0o600)
    print(PIN.read_text())


def info():
    plan, _ = base.restore_info()
    raw = v.secure(ARCHIVE).read_bytes()
    assert v.sha(raw) == v.secure(PIN).read_text()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        final = json.loads(z.read("final.json"))
        prev = {p: z.read(p.name) for p in TARGETS}
    assert plan["after"].keys() == final.keys()
    assert all(plan["after"][str(k)] == v.sha(val) for k, val in prev.items())
    assert all(plan["after"][str(p)] == final[str(p)] for p in base.TARGETS if p not in TARGETS)
    return plan, prev, final


def change(undo):
    plan, prev, final = info()
    before = base.snapshot()
    blobs = prev if undo else base.staged()
    if not undo:
        assert base.hashes(blobs) == final and before in (plan["after"], final)
    wanted = plan["after"] if undo else final
    for key, h in before.items():
        assert h in (plan["after"][key], final[key]), key
    home = v.idle()
    old.quiet(home)
    # Code is loaded per call. No restart of the desktop or Agent is necessary.
    for p in list(TARGETS) if undo else list(reversed(TARGETS)):
        if before[str(p)] == wanted[str(p)]:
            continue

        def safe():
            old.quiet(home)
            assert base.digest(base.read(p)) == before[str(p)], p

        v.atomic(p, blobs[p], base.mode(p), safe)
    assert base.snapshot() == wanted
    v.system("restart", base.UNIT)
    plan["after"] = wanted
    base.verify(plan, True)


def main(cmd):
    if cmd == "backup":
        prep()
        info()
        return
    plan, prev, final = info()
    if cmd == "verify":
        now = base.snapshot()
        if now == final:
            plan["after"] = final
        base.verify(plan, now != plan["before"])
        print("final" if now == final else "earlier")
        return
    with maintenance():
        if cmd == "install":
            try:
                change(False)
            except BaseException:
                change(True)
                raise
        elif cmd == "restore":
            now = base.snapshot()
            if all(x in (plan["after"][k], final[k]) for k, x in now.items()):
                change(True)
            base.apply(True)
        else:
            raise SystemExit("backup|install|verify|restore")


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    with (HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main(sys.argv[1])
