"""Run inside the paired board's mgo/build/perf62 directory. No credentials or user data.
Prepare and verify the archive for 'apps' or 'all' before install. 'restore' can also
recover a partial deployment without the staged files. An additive SQLite index is
backward compatible and never removed by a binary rollback.
"""

import fcntl, io, json, os, subprocess, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import release55 as old
from verify_buddy import maintenance

r, v = old.r, old.v
SDK = Path("/opt/pineacam/apps16").resolve(strict=True)
assert SDK.parent == Path("/opt/pineacam") and SDK.name.startswith("rust-")
BIN = Path("/usr/local/libexec")
UNITS = Path("/etc/systemd/system")
WATCH = "avahi-monitor.service"
IDLE = "pinea-idle.service"
MON = "pinea-network.service"
DROP = UNITS / (WATCH + ".d") / "62-pinea.conf"
FILES = {
    BIN / "pinea-network": "pinea-network",
    v.LIVE: "build/service52",
    r.B / "go-agent": "build/worker53",
    SDK / "settings/libapp.so": "libapp.so",
    SDK / "sdk/pinea_runtime.py": "pinea_runtime.py",
    **{
        r.A / n: n
        for n in (
            "go-ui53",
            "live.py",
            "protocol.py",
            "headless54.py",
            "background.py",
            "live.cpython-313-aarch64-linux-gnu.so",
            "protocol.cpython-313-aarch64-linux-gnu.so",
        )
    },
    r.D / "buddy_io.py": "buddy_io.py",
    r.D / "session.py": "session.py",
    r.FRONT: "frontend21",
}
SYSTEM = {
    BIN / "pinea-avahi-watch": "pinea-avahi-watch",
    BIN / "pinea-idle": "system/pinea-idle",
    UNITS / IDLE: "system/" + IDLE,
    DROP: "system/" + DROP.name,
}
ARCHIVE = HERE / "before62.zip"
PIN = ARCHIVE.with_suffix(".sha256")


def files(scope):
    assert scope in ("apps", "all")
    return FILES if scope == "apps" else {**FILES, **SYSTEM}


def mode(p):
    return (
        0o755
        if p.name
        in (
            "pinea-network",
            "minicpm-go",
            "go-agent",
            "libapp.so",
            "go-ui53",
            "frontend21",
            "pinea-idle",
            "pinea-avahi-watch",
        )
        else 0o644
    )


def read(p):
    if not os.path.lexists(p):
        return None
    v.secure(p.parent)
    v.secure(p)
    st = p.stat()
    assert p.is_file() and st.st_nlink == 1 and st.st_gid == 0 and st.st_mode & 0o7777 == mode(p), p
    return p.read_bytes()


def snapshot(scope):
    return {p: read(p) for p in files(scope)}


def hashes(data):
    return {str(p): old.digest(raw) for p, raw in data.items()}


def staged(scope):
    blobs = {}
    for p, src in files(scope).items():
        raw = v.secure(HERE / src).read_bytes()
        assert raw and len(raw) < 10_000_000
        if p.suffix == ".py":
            compile(raw, p.name, "exec")
        elif not src.startswith("system/"):
            assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00"
        blobs[p] = raw
    digest = v.sha(blobs[r.A / "go-ui53"])
    lines = blobs[r.D / "session.py"].splitlines()
    assert any(f'GO53_ELF{sep}"{digest}"'.encode() in lines for sep in ("=", " = "))
    return blobs


def validate(scope):
    prev = snapshot(scope)
    assert {p for p, raw in prev.items() if raw is None} == (
        set(SYSTEM) if scope == "all" else set()
    )
    if scope == "all":
        assert not os.path.lexists(UNITS / "multi-user.target.wants" / IDLE)
        assert not os.path.lexists(DROP.parent)
        assert (
            v.sha((UNITS / WATCH).read_bytes())
            == "0216f5d224e1cca0f3ad21b600a1b5c47c179ddee1e060de7c64448c8721e8ee"
        )
        assert (
            v.sha(Path("/opt/scripts/avahi-monitor.sh").read_bytes())
            == "37818b78a39919f9336b91ea27436cd21e3d0400701132b0473622b07182d878"
        )
        subprocess.run([HERE / "pinea-avahi-watch", "--check"], check=True)
    v.healthy(v.sha(prev[v.LIVE]))
    plan = dict(scope=scope, before=hashes(prev), after=hashes(staged(scope)))
    print("checked", len(prev), "files", flush=True)
    return plan, prev


def backup(scope):
    assert not os.path.lexists(ARCHIVE) and not os.path.lexists(PIN)
    plan, prev = validate(scope)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for p, raw in prev.items():
            if raw is not None:
                z.writestr(str(p.relative_to("/")), raw)
        z.writestr("plan.json", json.dumps(plan, sort_keys=True))
    v.atomic(ARCHIVE, data.getvalue(), 0o600)
    v.atomic(PIN, v.sha(data.getvalue()).encode(), 0o600)
    assert info()[0] == plan
    print("backup verified", PIN.read_text(), flush=True)


def info():
    data = v.secure(ARCHIVE).read_bytes()
    assert v.sha(data) == v.secure(PIN).read_text()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        plan = json.loads(z.read("plan.json"))
        prev = {
            p: None if p in SYSTEM else z.read(str(p.relative_to("/")))
            for p in files(plan["scope"])
        }
    assert hashes(prev) == plan["before"] and plan["before"].keys() == plan["after"].keys()
    return plan, prev


def verify(plan, forward):
    expected = plan["after" if forward else "before"]
    assert hashes(snapshot(plan["scope"])) == expected
    v.healthy(expected[str(v.LIVE)])
    assert v.system("is-active", "pineadesk.service") == "active"
    assert (Path("/proc") / v.BOARD.read_text().split()[0] / "exe").samefile(r.FRONT)
    assert v.system("is-active", MON) == "active"
    if plan["scope"] == "all":
        assert v.system("is-active", WATCH) == "active"
        if forward:
            assert (
                v.system("is-active", IDLE) == "active"
                and v.system("is-enabled", IDLE) == "enabled"
            )
            assert (
                Path("/proc") / v.system("show", WATCH, "-p", "MainPID", "--value") / "exe"
            ).samefile(BIN / "pinea-avahi-watch")
    print(
        "verified installed" if forward else "verified original",
        len(expected),
        "files and services",
    )


def switch(undo):
    plan, prev = info()
    scope = plan["scope"]
    current = hashes(snapshot(scope))
    target = plan["before" if undo else "after"]
    for k, val in current.items():
        assert val in (plan["before"][k], plan["after"][k]), k
    if not undo:
        if current == target:
            return verify(plan, True)
        assert current == plan["before"]
        validate(scope)
    data = prev if undo else staged(scope)
    assert hashes(data) == target
    token = old.ready(undo, {plan[a][str(r.FRONT)] for a in ("before", "after")})
    home = str(token[0]) + " home"

    def guard():
        old.quiet(home)

    guard()
    if scope == "all":
        if undo:
            if (UNITS / IDLE).exists():
                if (BIN / "pinea-idle").exists():
                    subprocess.run([BIN / "pinea-idle", "--restore"], check=True)
                v.system("disable", "--now", IDLE)
        else:
            DROP.parent.mkdir()
            DROP.parent.chmod(0o755)
    for p, raw in data.items():
        if current[str(p)] == target[str(p)]:
            continue

        def unchanged():
            guard()
            assert old.digest(read(p)) == current[str(p)], p

        if raw is None:
            unchanged()
            old.remove(p)
        else:
            v.atomic(p, raw, mode(p), unchanged)
    assert hashes(snapshot(scope)) == target
    guard()
    if scope == "all":
        if undo and DROP.parent.exists() and not any(DROP.parent.iterdir()):
            DROP.parent.rmdir()
        v.system("daemon-reload")
        v.system("restart", WATCH)
        if not undo:
            v.system("enable", "--now", IDLE)
    v.system("restart", MON)
    assert v.idle() == home
    guard()
    if not (Path("/proc") / str(token[0]) / "exe").samefile(r.FRONT):
        r.restart(token)
    v.idle()
    v.restart(target[str(v.LIVE)])
    verify(plan, not undo)


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    v.secure(HERE)
    with (HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "check":
            validate(sys.argv[2])
        elif cmd == "backup":
            backup(sys.argv[2])
        elif cmd == "verify":
            plan, _ = info()
            verify(plan, hashes(snapshot(plan["scope"])) == plan["after"])
        elif cmd in ("install", "restore"):
            with maintenance():
                try:
                    switch(cmd == "restore")
                except BaseException:
                    if cmd == "install":
                        plan, _ = info()
                        if hashes(snapshot(plan["scope"])) != plan["before"]:
                            switch(True)
                    raise
        else:
            raise SystemExit("check apps|all, backup apps|all, verify, install, restore")
