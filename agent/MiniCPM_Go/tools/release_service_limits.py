"""Install the paired ARM64 service and its matching systemd unit at idle."""

import sys, os, tempfile, subprocess, re, pwd, fcntl
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_service_isolation as v

UNIT_PATH = Path("/etc/systemd/system") / v.UNIT
OLD = (
    "5c29280e8c841b1d890d6ee0d43eae6602dded7de58f3b378ddbbd1dbb15acbc",
    "ee8093f59680df79f2229bd77134095678464091e5a43c643aa1bce33e31f409",
)
NEW = (
    "928f1e4911710894eca8ee536b5d404fa5c8d5b4b864e02565144da6e8310074",
    "d019ec3e0d24c84deacb413e7242b99d2c95df4fa244dae53d6c5601a2ace890",
)


def fingerprints(pair):
    return tuple(map(v.sha, pair))


def read(binary, unit):
    assert v.secure(unit).is_file() and unit.stat().st_nlink == 1
    return (v.executable(binary), unit.read_bytes())


def current():
    assert v.property_of("WorkingDirectory") == str(v.DATA)
    assert v.property_of("User") == "minicpm-go"
    assert v.property_of("Restart") == "on-failure"
    assert v.property_of("FragmentPath") == str(UNIT_PATH)
    assert v.property_of("DropInPaths") == "" and v.property_of("NeedDaemonReload") == "no"
    assert (v.LIVE.stat().st_mode & 0o777, UNIT_PATH.stat().st_mode & 0o777) == (0o755, 0o644)
    return read(v.LIVE, UNIT_PATH)


def verify_process(pid, private=v.DATA):
    proc = Path("/proc", str(pid))
    attrs = dict(
        line.split(":", 1) for line in (proc / "status").read_text().splitlines() if ":" in line
    )
    assert set(map(int, attrs["Uid"].split())) == {pwd.getpwnam("minicpm-go").pw_uid}
    assert int(attrs["CapEff"], 16) == int(attrs["CapBnd"], 16) == 0
    assert int(attrs["NoNewPrivs"]) == 1 and int(attrs["Seccomp"]) == 2
    assert not (proc / "root/dev/fb0").exists()
    assert (proc / "root/dev/null").is_char_device()
    assert (proc / "ns/mnt").readlink() != Path("/proc/self/ns/mnt").readlink()
    mounts = {
        fields[4]: fields[5].split(",")
        for fields in map(str.split, (proc / "mountinfo").read_text().splitlines())
    }
    assert "ro" in mounts["/"] and "rw" in mounts[str(private)]
    limits = (proc / "limits").read_text()
    for name, val in [
        ("address space", 160 * 1024 * 1024),
        ("processes", 10),
        ("open files", 128),
        ("core file size", 0),
    ]:
        assert re.search(rf"^Max {name}\s+{val}\s+{val}\b", limits, re.M), name
    print(
        "verified pid",
        pid,
        "non-root, private devices, ro /, rw data, seccomp, no capabilities, AS 160MiB, NPROC 10, NOFILE 128, CORE 0",
        flush=True,
    )


def test_running(pair):
    assert current() == pair
    pid = v.healthy(v.sha(pair[0]))
    if fingerprints(pair) == NEW:
        verify_process(pid)
    assert v.property_of("MainPID") == str(pid)
    return pid


def candidate():
    v.secure(ROOT)
    v.secure(v.BUILD.parent)
    pair = read(v.BUILD, ROOT / v.UNIT)
    assert fingerprints(pair) == NEW
    subprocess.run(["systemd-analyze", "verify", str(ROOT / v.UNIT)], timeout=20, check=True)
    return pair


def backup(name):
    assert re.fullmatch(r"service26-[a-z0-9_]{8}", name)
    folder = v.secure(v.secure(v.BACKUP) / name)
    assert not folder.stat().st_mode & 0o077
    old = read(folder / v.LIVE.name, folder / v.UNIT)
    assert fingerprints(old) == OLD
    return old


def activate(pair):
    v.system("daemon-reload")
    pid = v.restart(v.sha(pair[0]))
    assert test_running(pair) == pid
    print("healthy HTTP 200/403, pid", pid, flush=True)


def transition(before, after):
    from verify_buddy import maintenance

    with maintenance():
        token = v.idle()
        pid = test_running(before)

        def guard():
            assert v.idle() == token and test_running(before) == pid

        def guard_binary():
            assert v.idle() == token and v.healthy(v.sha(before[0])) == pid
            assert read(v.LIVE, UNIT_PATH) == (before[0], after[1])

        try:
            # systemd retains its loaded unit until daemon-reload. Delay the
            # executable rename until the last possible idle check.
            v.atomic(UNIT_PATH, after[1], 0o644, guard)
            v.atomic(v.LIVE, after[0], 0o755, guard_binary)
            activate(after)
        except BaseException:
            binary, unit = read(v.LIVE, UNIT_PATH)
            if unit == after[1] and binary in (before[0], after[0]):
                v.atomic(UNIT_PATH, before[1], 0o644)
                if binary == after[0]:
                    v.atomic(v.LIVE, before[0], 0o755)
                    activate(before)
                else:
                    # Pre-commit cancellation should not interrupt the worker.
                    v.system("daemon-reload")
            raise


def main(args):
    v.secure(v.LIVE.parent)
    assert v.secure(v.LIVE.parent / ".minicpm-go").is_file()
    live = current()
    fp = fingerprints(live)
    assert fp in (NEW, OLD)
    test_running(live)
    if len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        assert fp == NEW
        old = backup(args[1])
        print("verified", args[1], flush=True)
        if args[0] == "--idle-restore":
            transition(live, old)
        return
    assert args in (["--check"], ["--idle-install"])
    build = candidate()
    print("candidate verified, running", "v26" if fp == NEW else "v25", flush=True)
    if args == ["--check"]:
        return
    assert fp == OLD
    v.BACKUP.mkdir(exist_ok=True, mode=0o700)
    assert not v.secure(v.BACKUP).stat().st_mode & 0o077
    folder = Path(tempfile.mkdtemp(dir=v.BACKUP, prefix="service26-"))
    v.atomic(folder / v.LIVE.name, live[0], 0o600)
    v.atomic(folder / v.UNIT, live[1], 0o600)
    assert backup(folder.name) == live
    print("snapshot", folder.name, flush=True)
    transition(live, build)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit("Requires paired board, root, assertions")
    os.umask(0o077)
    sys.path.insert(0, str(ROOT.parents[1] / "desk/tools"))
    with open("/run/minicpm-service26.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main(sys.argv[1:])
