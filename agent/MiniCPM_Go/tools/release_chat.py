"""Run in the board's private mgo/build/chat63 staging directory.
Use check apps, backup apps, install, verify, restore. Migrations are additive.
Only exact approved binaries and sources are archived. No databases or keys.
"""

import fcntl, io, json, os, subprocess, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import release_navigation as old
from verify_buddy import maintenance

r, v = old.r, old.v
SDK = Path("/opt/pineacam/apps16").resolve(strict=True)
assert SDK.parent == Path("/opt/pineacam") and SDK.name.startswith("rust-")
BIN = Path("/usr/local/libexec")
MON = "pinea-network.service"
FILES = {
    r.B / "worker.py": "worker.py",
    **{r.D / n: n for n in ("agent_bridge.py", "operator51.py", "client.py", "main.py")},
    SDK / "camera/capture_adapter.py": "capture_adapter.py",
    SDK / "photos/libapp.so": "album63.so",
    **{SDK / "sdk" / n: n for n in ("sdk_sequence.py", "sdk_controls.py")},
    **{
        r.A / n: n
        for n in (
            "workspace54.py",
            "bridge54.py",
            "harness.py",
            "harness.cpython-313-aarch64-linux-gnu.so",
        )
    },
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
ARCHIVE = HERE / "before63.zip"
PIN = ARCHIVE.with_suffix(".sha256")


def files(scope):
    assert scope in ("apps",)
    return FILES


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
    ui_sha = v.sha(blobs[r.A / "go-ui53"])
    assert any(
        (key + sep + '"' + ui_sha + '"').encode() in blobs[r.D / "session.py"].splitlines()
        for sep in ("=", " = ")
        for key in ("GO53_ELF", "GO53_PORTABLE_ELF", "GO53_MODULAR_ELF", "GO_FRONTEND_ELF")
    )
    return blobs


def validate(scope):
    prev = snapshot(scope)
    assert all(prev.values())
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
        prev = {p: z.read(str(p.relative_to("/"))) for p in files(plan["scope"])}
    assert hashes(prev) == plan["before"] and plan["before"].keys() == plan["after"].keys()
    return plan, prev


def verify(plan, forward):
    expected = plan["after" if forward else "before"]
    assert hashes(snapshot(plan["scope"])) == expected
    v.healthy(expected[str(v.LIVE)])
    assert v.system("is-active", "pineadesk.service") == "active"
    assert (Path("/proc") / v.BOARD.read_text().split()[0] / "exe").samefile(r.FRONT)
    assert v.system("is-active", MON) == "active"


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
            raise SystemExit("check apps, backup apps, verify, install, restore")
