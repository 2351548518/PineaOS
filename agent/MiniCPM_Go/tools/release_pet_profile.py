"""Run python3 -IB release_pet_profile.py backup|install|verify|restore in build/desk60.

Stage the four named artifacts and staged.json (filename -> lowercase SHA-256)
before backup. The archive pins this exact build. Recovery needs only the
archive and journal alongside this script, even after an interrupted restore.
"""

import fcntl
import io
import json
import os
from pathlib import Path
import re
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import release_navigation as previous

r, v = previous.r, previous.v
FILES = (r.A / "go-ui53", r.A / "companion54.py", r.D / "session.py", r.FRONT)
OLD = {
    "go-ui53": "f2f4d8e1ead6f9b8a4623762e040ebfa8d3fe36fbe527cccd8d348a7270bd37b",
    "companion54.py": "1887240fea99d72bc430a0d611b48acd6743ca4be2c47e63bfd891a3f381c437",
    "session.py": "24e299ef5641818618d99d4938be0204be9658005c0535c7a44eae6074ca1e7a",
    "frontend21": "231c9e65c9fb8c4aab020a97b179397ffa52d1f767a2299fea1b7a2939ad8ffd",
}
ENTRY = "e642f8da7caab155e3fb0b32a9f4770378ff5640e596feaff95b266d210a7b46"
BACKUP = HERE / "backup60.zip"
STATE = HERE / "current60.json"


def mode(path):
    return 0o644 if path.suffix == ".py" else 0o755


def read(path, live=False):
    v.secure(path.parent)
    info = v.secure(path).stat()
    assert path.is_file() and info.st_nlink == 1, path
    if live:
        assert info.st_gid == 0 and info.st_mode & 0o7777 == mode(path), path
    return path.read_bytes()


def hashes(data):
    return {name: v.sha(raw) for name, raw in data.items()}


def snapshot():
    return {p.name: read(p, live=True) for p in FILES}


def check(data, expected):
    assert data.keys() == OLD.keys() and hashes(data) == expected, "program digest mismatch"
    for name, raw in data.items():
        if name.endswith(".py"):
            compile(raw, name, "exec")
        else:
            assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\0", name
    assert 10000 < len(data["go-ui53"]) <= 6 * 1024 * 1024
    lines = data["session.py"].splitlines()
    assert any(('GO53_ENTRY' + sep + '"' + ENTRY + '"').encode() in lines for sep in ("=", " = "))
    assert any(
        (key + sep + '"' + expected["go-ui53"] + '"').encode() in lines
        for sep in ("=", " = ")
        for key in ("GO53_ELF", "GO53_PORTABLE_ELF", "GO53_MODULAR_ELF", "GO_FRONTEND_ELF")
    )


def staged():
    plan = json.loads(read(HERE / "staged.json"))
    assert plan.keys() == OLD.keys() and all(re.fullmatch("[0-9a-f]{64}", h) for h in plan.values())
    data = {p.name: read(HERE / p.name) for p in FILES}
    check(data, plan)
    assert all(plan[k] != OLD[k] for k in ("go-ui53", "session.py", "frontend21"))
    return plan, data


def journal(digest, current, pending):
    record = dict(backup=digest, current=current, pending=pending)
    v.atomic(STATE, json.dumps(record, sort_keys=True).encode(), 0o600)


def unpack():
    raw = read(BACKUP)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert sorted(z.namelist()) == sorted([*OLD, "manifest.json"])
        saved = {k: z.read(k) for k in OLD}
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["paths"] == [str(p) for p in FILES]
    check(saved, OLD)
    plan = manifest["new"]
    assert plan.keys() == OLD.keys() and all(re.fullmatch("[0-9a-f]{64}", h) for h in plan.values())
    return v.sha(raw), plan, saved


def backup():
    assert not os.path.lexists(STATE), "already initialized, use verify"
    initial = snapshot()
    check(initial, OLD)
    plan, _ = staged()
    if not os.path.lexists(BACKUP):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
            for name, data in initial.items():
                z.writestr(name, data)
            z.writestr("manifest.json", json.dumps(dict(new=plan, paths=[str(p) for p in FILES])))
        v.atomic(BACKUP, buf.getvalue(), 0o600)
    # Repeating backup is safe if power failed between these two atomic writes.
    digest, frozen, _ = unpack()
    assert plan == frozen and hashes(snapshot()) == OLD
    journal(digest, OLD, False)
    print("Backup", digest, flush=True)


def healthy(expected):
    check(snapshot(), expected)
    assert v.system("is-active", "pineadesk.service") == "active"
    pid = int(v.BOARD.read_text().split()[0])
    assert (Path("/proc") / str(pid) / "exe").samefile(r.FRONT), "stale desktop process"


def apply(cmd):
    digest, plan, saved = unpack()
    state = json.loads(read(STATE))
    current = state["current"]
    assert state["backup"] == digest and current in (OLD, plan)
    before = hashes(snapshot())
    restoring = cmd == "restore"
    if state["pending"]:
        assert restoring, "interrupted update, run restore when idle"
        assert all(before[k] in (OLD[k], plan[k]) for k in OLD), "unrelated change"
    else:
        assert before == current, "unrecorded change"
    if cmd == "verify":
        healthy(current)
        print("Verified", len(FILES), "files", "original" if current == OLD else "v60", digest)
        return
    if restoring:
        target, data = OLD, saved
    else:
        target, data = staged()
        assert target == plan, "different build from backup"
        healthy(current)
    if before == target and not state["pending"]:
        healthy(target)
        print("Already", cmd, flush=True)
        return

    token = previous.ready(restoring, {OLD["frontend21"], plan["frontend21"]})
    home = str(token[0]) + " home"
    journal(digest, current, True)
    try:
        # Replace the resident executable last. The guard runs after the
        # temporary file is fsynced and immediately before each rename.
        for path in FILES:
            name = path.name
            if before[name] == target[name]:
                continue

            def guard():
                assert v.sha(read(path, live=True)) == before[name], path
                previous.quiet(home)

            v.atomic(path, data[name], mode(path), guard)
        check(snapshot(), target)
        assert v.idle() == home
        previous.quiet(home)
        # A previous attempt may have died between rename and restart.
        if not (Path("/proc") / str(token[0]) / "exe").samefile(r.FRONT):
            r.restart(token)
        healthy(target)
        journal(digest, target, False)
    except BaseException:
        # Never overwrite an unrelated change or interrupt new activity.
        # If guarded rollback cannot proceed the durable journal stays pending.
        if not restoring and json.loads(read(STATE))["pending"]:
            apply("restore")
        raise
    print("Applied", cmd, len(FILES), "files verified", flush=True)


def main(args):
    if (
        not __debug__
        or os.geteuid()
        or len(args) != 1
        or args[0] not in ("backup", "install", "verify", "restore")
    ):
        raise SystemExit(
            "Use root: python3 -IB release_pet_profile.py backup|install|verify|restore"
        )
    os.umask(0o077)
    v.secure(HERE)
    assert v.sha(read(r.A / "main.py")) == ENTRY, "unexpected application entry"
    with os.fdopen(
        os.open(HERE / "release.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args[0] == "backup":
            backup()
        elif args[0] == "install":
            from verify_buddy import maintenance

            with maintenance():
                apply("install")
        else:
            apply(args[0])


if __name__ == "__main__":
    main(sys.argv[1:])
