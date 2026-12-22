"""Paired device only. Do not run the gadget script or restart networking."""

import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

HOSTS = Path("/etc/hosts")
GADGET = Path("/opt/scripts/usb-gadget.sh")
BACKUPS = Path("/root/pineadesk-rollback")
SHA = "64f631d7a0017001562bbe776c294da68e77fe4a07b6707a07030dbb4ef15a50"
END = b'\techo "end ${ipv4_prefix}.200"\n'
EXTRA = b'\techo "max_leases 101"\n'


def inspect(path):
    st = path.lstat()
    assert path.resolve(strict=True) == path and stat.S_ISREG(st.st_mode)
    assert st.st_uid == st.st_gid == 0 and st.st_nlink == 1
    assert not st.st_mode & 0o022
    return stat.S_IMODE(st.st_mode), path.read_bytes()


def candidate(old):
    assert hashlib.sha256(old).hexdigest() == SHA and old.count(END) == 1
    new = old.replace(END, END + EXTRA)
    for data in (old, new):
        subprocess.run(["/bin/bash", "-n"], input=data, check=True)
        # Evaluate ONLY the known, hash-pinned configuration writer with dummy inputs.
        body = (
            b"gen_udhcpd_conf() {"
            + data.split(b"gen_udhcpd_conf() {", 1)[1].split(b"\n}", 1)[0]
            + b"\n}\n"
        )
        for nic in (b"usb0", b"usb1"):
            out = subprocess.check_output(
                ["/bin/bash", "--noprofile", "--norc"],
                env={},
                input=body + b"gen_udhcpd_conf " + nic + b" 192.0.2\n",
            )
            rows = out.splitlines()
            assert (
                b"interface " + nic in rows
                and b"start 192.0.2.100" in rows
                and b"end 192.0.2.200" in rows
            )
            assert rows.count(b"max_leases 101") == int(data == new)
    return new


def atomic(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(content)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            os.fsync(temp.fileno())
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def readable():
    return all(
        subprocess.run(["/usr/sbin/runuser", "-u", user, "--", "test", "-r", str(HOSTS)]).returncode
        == 0
        for user in ("systemd-resolve", "minicpm-go")
    )


def check_snapshot(folder):
    assert (
        folder.parent == BACKUPS
        and folder.name.startswith("boot25-")
        and folder.resolve(strict=True) == folder
    )
    assert folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077
    assert inspect(folder / "hosts") == (0o600, b"\n")
    mode, old = inspect(folder / "usb-gadget.sh")
    assert mode == 0o755 and inspect(GADGET) == (mode, candidate(old))
    assert inspect(HOSTS) == (0o644, b"\n")
    return old


def run(args):
    if not __debug__ or os.getuid() != 0 or os.uname().machine != "aarch64":
        raise SystemExit(2)
    if len(args) == 2 and args[0] in ("--verify", "--restore"):
        old = check_snapshot(BACKUPS / args[1])
        if args[0] == "--restore":
            atomic(GADGET, old, 0o755)
            HOSTS.chmod(0o600)
            print("Original configuration restored")
        else:
            assert readable()
            print(
                "Verified live modes, resolver access, both generated pools, backup and rollback hashes"
            )
        return
    if args not in (["--check"], ["--apply"]):
        raise SystemExit("Use --check, --apply, --verify NAME or --restore NAME")
    assert inspect(HOSTS) == (0o600, b"\n")
    mode, old = inspect(GADGET)
    assert mode == 0o755
    new = candidate(old)
    print("Preflight passed, readable before", readable(), flush=True)
    if args == ["--check"]:
        return
    assert (
        BACKUPS.resolve(strict=True) == BACKUPS
        and BACKUPS.stat().st_uid == 0
        and not BACKUPS.stat().st_mode & 0o022
    )
    folder = Path(tempfile.mkdtemp(prefix="boot25-", dir=BACKUPS))
    atomic(folder / "hosts", b"\n", 0o600)
    atomic(folder / "usb-gadget.sh", old, mode)
    assert inspect(folder / "hosts") == inspect(HOSTS)
    assert inspect(folder / "usb-gadget.sh") == inspect(GADGET)
    print("snapshot", folder.name, flush=True)
    try:
        HOSTS.chmod(0o644)
        assert readable()
        atomic(GADGET, new, mode)
        check_snapshot(folder)
    except BaseException:
        if inspect(GADGET) == (mode, new):
            atomic(GADGET, old, mode)
        if inspect(HOSTS) == (0o644, b"\n"):
            HOSTS.chmod(0o600)
        raise
    print("Applied without touching live links, daemons or lease state")


if __name__ == "__main__":
    run(sys.argv[1:])
