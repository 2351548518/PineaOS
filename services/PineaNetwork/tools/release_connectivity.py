"""Run in the paired board's MiniCPM_Go/build/net61 directory. No key or user data in archives."""

from pathlib import Path
import fcntl, io, json, os, socket, subprocess, sys, time, zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import release55 as old
from verify_buddy import maintenance

r, v = old.r, old.v
UNIT = "pinea-network.service"
HOOK = Path("/usr/share/udhcpc/default.script.d/61-pinea-dns")
SDK = Path("/opt/pineacam/apps16/settings").resolve(strict=True)
assert SDK.parent.parent == Path("/opt/pineacam") and SDK.parent.name.startswith("rust-")
assert (
    v.sha(Path("/usr/share/udhcpc/default.script").read_bytes())
    == "3b60ef890b600d9b0b5d57cad62c86a92afbdc033d8b3281ef06872e4190f52d"
)
TARGETS = {
    Path("/usr/local/libexec/pinea-network"): "pinea-network",
    Path("/etc/systemd/system") / UNIT: "system/" + UNIT,
    HOOK: "system/" + HOOK.name,
    r.B / "app/team_worker.py": "team_worker.py",
    r.B / "worker.py": "worker.py",
    r.B / "app/ambient_voice.py": "ambient_voice.py",
    r.B / "go-agent": "build/worker53",
    SDK / "libapp.so": "libapp.so",
    **{r.A / n: n for n in ("live.py", "live.cpython-313-aarch64-linux-gnu.so", "background.py")},
    **{
        r.D / n: n
        for n in ("buddy.py", "buddy_io.py", "pacing.py", "desktop_ui.py", "quick_panel.py")
    },
    r.FRONT: "frontend21",
}
ZIP = HERE / "before61.zip"
PIN = HERE / "before61.sha256"
STATUS = Path("/run/pinea-network/status")


def mode(p):
    return (
        0o755
        if p.name in ("pinea-network", HOOK.name, "frontend21", "go-agent", "libapp.so")
        else 0o644
    )


def read(p):
    if not os.path.lexists(p):
        return None
    v.secure(p)
    assert p.is_file() and p.stat().st_nlink == 1 and p.stat().st_gid == 0
    assert (p.stat().st_mode & 0o7777) == mode(p), p
    return p.read_bytes()


def digest(raw):
    return v.sha(raw) if raw is not None else "-"


def hashes(raw):
    return {str(p): digest(blob) for p, blob in raw.items()}


def staged():
    result = {}
    for p, s in TARGETS.items():
        raw = v.secure(HERE / s).read_bytes()
        assert raw and len(raw) < 10_000_000
        if p.suffix == ".py":
            compile(raw, p.name, "exec")
        elif p != HOOK and p.name != UNIT:
            assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00"
        result[p] = raw
    return result


def backup():
    assert not ZIP.exists() and not PIN.exists()
    assert not Path("/run/resolvconf/interface/wlan0.udhcpc").exists()
    previous = {p: read(p) for p in TARGETS}
    assert {p.name for p, b in previous.items() if b is None} == {UNIT, "pinea-network", HOOK.name}
    assert not os.path.lexists("/etc/systemd/system/multi-user.target.wants/" + UNIT)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for p, blob in previous.items():
            if blob is not None:
                z.writestr(p.name, blob)
        z.writestr(
            "release.json",
            json.dumps(
                dict(
                    before=hashes(previous),
                    after=hashes(staged()),
                    olddir=HOOK.parent.exists(),
                    service=v.sha(v.executable(v.LIVE)),
                ),
                sort_keys=True,
            ),
        )
    v.atomic(ZIP, data.getvalue(), 0o600)
    v.atomic(PIN, v.sha(data.getvalue()).encode(), 0o600)
    restore_info()
    print("verified backup", PIN.read_text())


def restore_info():
    data = v.secure(ZIP).read_bytes()
    assert v.sha(data) == v.secure(PIN).read_text()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        plan = json.loads(z.read("release.json"))
        previous = {p: z.read(p.name) if p.name in z.namelist() else None for p in TARGETS}
    assert hashes(previous) == plan["before"] and plan["after"].keys() == plan["before"].keys()
    assert plan["service"] == v.sha(v.executable(v.LIVE))
    return plan, previous


def snapshot():
    return hashes({p: read(p) for p in TARGETS})


def check_service():
    assert v.system("is-enabled", UNIT) == "enabled" and v.system("is-active", UNIT) == "active"
    end = time.monotonic() + 12
    while time.monotonic() < end:
        if STATUS.is_file() and Path("/run/pinea-network/check.sock").is_socket():
            fields = dict(x.split("=", 1) for x in STATUS.read_text().splitlines())
            if fields["state"] != "checking":
                print("network health", fields["state"], fields["total_ms"], "ms")
                return
        time.sleep(0.16)
    raise RuntimeError("Monitor is not answering")


def verify(plan, after):
    assert snapshot() == plan["after" if after else "before"]
    if after:
        check_service()
    assert v.system("is-active", "pineadesk.service") == "active"
    assert (Path("/proc") / v.BOARD.read_text().split()[0] / "exe").samefile(r.FRONT)
    v.healthy(plan["service"])
    print("verified", len(TARGETS), "targets and resident services", flush=True)


def revert_dns():
    lease = Path("/run/resolvconf/interface/wlan0.udhcpc")
    if not lease.is_file():
        return
    # Restore the firmware's in-memory form, using the current lease (never old addresses).
    data = lease.read_text().splitlines()
    subprocess.run(["/usr/sbin/resolvconf", "-d", "wlan0.udhcpc"], check=True)
    out = Path("/run/resolvconf/resolv.conf")
    if Path("/etc/resolv.conf").resolve() == out and not Path("/boot/resolv.conf").exists():
        with v.secure(out).open("a") as f:
            for line in data:
                if line.startswith(("nameserver ", "search ")):
                    f.write(line + " # wlan0\n")


def apply(restoring):
    plan, previous = restore_info()
    before = snapshot()
    for k, d in before.items():
        assert d in (plan["before"][k], plan["after"][k]), k
    data = previous if restoring else staged()
    target = plan["before" if restoring else "after"]
    assert hashes(data) == target
    if not restoring:
        if before == target:
            return verify(plan, True)
        assert before == plan["before"]
    token = old.ready(restoring, {plan[a][str(r.FRONT)] for a in ("before", "after")})
    home = str(token[0]) + " home"

    def guard():
        old.quiet(home)

    guard()
    if restoring:
        if (Path("/etc/systemd/system") / UNIT).exists():
            v.system("disable", "--now", UNIT)
    else:
        HOOK.parent.mkdir(mode=0o755, exist_ok=True)
        if not plan["olddir"]:
            HOOK.parent.chmod(0o755)
    for p, raw in data.items():
        if before[str(p)] == target[str(p)]:
            continue

        def unchanged():
            guard()
            assert digest(read(p)) == before[str(p)], p

        if raw is None:
            unchanged()
            old.remove(p)
        else:
            v.atomic(p, raw, mode(p), unchanged)
    assert snapshot() == target
    guard()
    v.system("daemon-reload")
    if restoring:
        revert_dns()
        if not plan["olddir"] and HOOK.parent.exists() and not any(HOOK.parent.iterdir()):
            HOOK.parent.rmdir()
    else:
        v.system("enable", "--now", UNIT)
        check_service()
    assert v.idle() == home
    guard()
    if not (Path("/proc") / str(token[0]) / "exe").samefile(r.FRONT):
        r.restart(token)
    v.idle()
    v.restart(plan["service"])
    verify(plan, not restoring)


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    v.secure(HERE)
    with (HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "backup":
            backup()
        elif cmd == "verify":
            plan, _ = restore_info()
            verify(plan, snapshot() == plan["after"])
        elif cmd in ("install", "restore"):
            with maintenance():
                try:
                    apply(cmd == "restore")
                except BaseException:
                    if cmd == "install":
                        plan, _ = restore_info()
                        snap = snapshot()
                        if snap != plan["before"] and all(
                            val in (plan["before"][k], plan["after"][k]) for k, val in snap.items()
                        ):
                            apply(True)
                    raise
        else:
            raise SystemExit("backup|verify|install|restore")
