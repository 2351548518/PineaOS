"""Upgrade the paired status daemon alone. No Harness configuration is touched."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

UNIT = "pineacam-board-status.service"
STAGE = Path(__file__).resolve().parent
APP = Path("/opt/pineacam/o5-board-status")
SERVICE = Path("/etc/systemd/system") / UNIT


def source(name):
    # Board payloads keep their historical flat staging layout.
    if name == UNIT and (STAGE.parents[1] / "system/units.toml").is_file():
        return STAGE.parents[1] / "system/services" / name
    return STAGE / name


BACKUPS = Path("/root/pineacam-status-rollback")
FILES = {"app": APP / "board_status.py", "unit": SERVICE}
OLD = {
    "app": "069dc55a5f05521484dbf75a7866da544ca2eb4a4f038cfd8577d757694c3766",
    "unit": "b9d1d2e89791eb0695933fc1b41d20cadcb3fd7af03c62ef35fd34d79601e55e",
}
PREVIOUS = {
    "app": "f93f9f0d29d81798b8df7044a99731535181360d258bc89f7cc9eace3d66cbe7",
    "unit": "a2879b0aebd7a015aaaf45b27a5903e53685cbca319013e835d6511753400811",
}
NEW = {
    "app": "1b05f7cc13609def271b7c9a3ce53092f35eeea98cd2b959ce02c99b01bfc7b8",
    "unit": PREVIOUS["unit"],
}


def secure(path):
    assert path.resolve(strict=True) == path
    st = path.lstat()
    assert st.st_uid == st.st_gid == 0 and not st.st_mode & 0o022, path
    return st


def checked(path, digest):
    st = secure(path)
    assert stat.S_ISREG(st.st_mode) and st.st_nlink == 1, path
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest, path
    return data


def write(path, data, mode):
    secure(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            os.fsync(temp.fileno())
            assert staged.read_bytes() == data
            os.replace(staged, path)
            fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            staged.unlink(missing_ok=True)


def system(*args):
    return subprocess.check_output(["systemctl", *args], timeout=20, text=True).strip()


def probe():
    c = http.client.HTTPConnection("127.0.0.1", 18765, timeout=2)
    try:
        c.request("POST", "/board-status", b"{}", {"Content-Type": "application/json"})
        r = c.getresponse()
        assert r.status == 200, r.status
        data = json.loads(r.read(4097))
    finally:
        c.close()
    assert abs(data["uptime_seconds"] - float(Path("/proc/uptime").read_text().split()[0])) < 3
    assert abs(data["root_total_gib"] - shutil.disk_usage("/").total / 2**30) < 0.02
    assert 0 < data["memory_available_mib"] <= data["memory_total_mib"]


def running(isolated):
    assert system("is-active", UNIT) == "active"
    pid = int(system("show", UNIT, "-p", "MainPID", "--value"))
    assert pid > 1
    probe()
    if isolated:
        proc = Path("/proc") / str(pid)
        fields = dict(
            line.split(":", 1) for line in (proc / "status").read_text().splitlines() if ":" in line
        )
        uid = int(fields["Uid"].split()[1])
        assert 61184 <= uid <= 65519, "expected a dynamic UID"
        assert int(fields["NoNewPrivs"]) == 1 and int(fields["Seccomp"]) == 2
        assert not any(int(fields[k], 16) for k in ("CapEff", "CapPrm", "CapBnd"))
        limits = (proc / "limits").read_text()
        for key, value in (
            ("address space", 96 * 1024**2),
            ("processes", 1),
            ("open files", 32),
            ("core file size", 0),
            ("file size", 0),
        ):
            assert re.search(rf"^Max {key}\s+{value}\s+{value}\s", limits, re.M), key
        mounts = [x.split() for x in (proc / "mountinfo").read_text().splitlines()]
        assert any(x[4] == "/" and "ro" in x[5].split(",") for x in mounts), "root writable"
        assert any(x[4] == "/dev" and "tmpfs" in x for x in mounts), "device mount"
        assert not (proc / "root/dev/fb0").exists(), "physical framebuffer visible"
        print(
            "HTTP 200, dynamic account, no capabilities, seccomp, rlimits, read-only root, private /dev"
        )
    assert int(system("show", UNIT, "-p", "MainPID", "--value")) == pid
    return pid


def restart(isolated):
    system("daemon-reload")
    system("restart", UNIT)
    for i in range(20):
        time.sleep(0.2)
        try:
            pid = running(isolated)
            time.sleep(0.4)
            assert running(isolated) == pid
            return
        except (OSError, http.client.HTTPException, subprocess.CalledProcessError):
            if i == 19:
                raise


def read_set(paths, hashes):
    return {
        key: checked(path, hashes["unit" if key == "copy" else key]) for key, path in paths.items()
    }


def previous_set(paths):
    # Check entire version pairs. Never combine a newer daemon with an
    # unverified unit, or drop isolation checks when restoring the last build.
    try:
        return read_set(paths, PREVIOUS), PREVIOUS
    except AssertionError:
        return read_set(paths, OLD), OLD


def swap(paths, before, after, isolated, *, previous_isolated=None):
    changed = []
    modes = {key: stat.S_IMODE(secure(path).st_mode) for key, path in paths.items()}
    try:
        for key, path in paths.items():
            assert path.read_bytes() == before[key], path
            changed.append(key)
            write(path, after[key], modes[key])
        restart(isolated)
    except BaseException:
        for key in reversed(changed):
            path = paths[key]
            if path.read_bytes() == after[key]:
                write(path, before[key], modes[key])
        if changed:
            restart(not isolated if previous_isolated is None else previous_isolated)
        raise


def main(args):
    if not __debug__ or os.geteuid() != 0:
        raise SystemExit("Run as root with assertions enabled")
    os.umask(0o077)
    secure(APP)
    secure(SERVICE.parent)
    assert system("show", UNIT, "-p", "FragmentPath", "--value") == str(SERVICE)
    paths = dict(FILES)
    if (APP / UNIT).is_file():
        paths["copy"] = APP / UNIT
    if len(args) == 2 and args[0] in ("--verify", "--restore"):
        assert re.fullmatch(r"status26-[a-z0-9_]{8}", args[1])
        saved = BACKUPS / args[1]
        assert not (secure(saved).st_mode | secure(BACKUPS).st_mode) & 0o077
        old, baseline = previous_set({key: saved / key for key in paths})
        try:
            new = read_set(paths, NEW)
        except AssertionError:
            if baseline is not OLD:
                raise
            new = read_set(paths, PREVIOUS)
        if args[0] == "--restore":
            swap(paths, new, old, baseline is PREVIOUS, previous_isolated=True)
            print("Original service restored")
        else:
            running(True)
            print("Verified old and current file hashes", saved.name)
        return
    if args not in (["--check"], ["--install"]):
        raise SystemExit("Use --check, --install, --verify NAME or --restore NAME")
    secure(STAGE)
    assert "+SECCOMP" in system("--version").split()
    for path in (Path("/etc/passwd"), Path("/etc/group")):
        assert not any(x.startswith("pinea-status:") for x in path.read_text().splitlines())
    old, baseline = previous_set(paths)
    new = read_set({key: STAGE / path.name for key, path in paths.items()}, NEW)
    subprocess.run(["systemd-analyze", "verify", str(STAGE / UNIT)], check=True, timeout=30)
    pid = running(baseline is PREVIOUS)
    print("Preflight OK", sorted(paths), flush=True)
    if args == ["--check"]:
        return
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    assert not secure(BACKUPS).st_mode & 0o077
    saved = Path(tempfile.mkdtemp(prefix="status26-", dir=BACKUPS))
    for key, data in old.items():
        write(saved / key, data, 0o600)
    assert read_set({key: saved / key for key in paths}, baseline) == old
    print("Snapshot", saved.name, flush=True)
    assert running(baseline is PREVIOUS) == pid
    swap(paths, old, new, True, previous_isolated=baseline is PREVIOUS)
    print("Status service healthy, rollback snapshot", saved.name)


if __name__ == "__main__":
    main(sys.argv[1:])
