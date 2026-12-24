"""Board-only isolated shell runtime. No changes to the existing Go service privileges."""

import hashlib, os, re, shutil, subprocess as sp, sys
from pathlib import Path

base = Path("/opt/pineacam/agentshell")
units = Path("/etc/systemd/system")
work = "opt-pineacam-agentshell-work.mount"
sock = "minicpm-shell.socket"
worker = "minicpm-shell@.service"
user = "minicpm-shell"


def system(*args):
    sp.run(["systemctl", *args], check=True)


def write(path, text, mode=0o644):
    temp = path.with_name(path.name + ".agent50tmp")
    with temp.open("x") as f:
        f.write(text)
    temp.chmod(mode)
    temp.replace(path)


def copy(source, path, destination=base):
    source = Path(source).resolve(strict=True)
    assert source.is_file() and source.stat().st_uid == 0 and not source.stat().st_mode & 0o022
    output = destination / path.lstrip("/")
    if output.exists():
        return
    output.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    shutil.copyfile(source, output)
    output.chmod(0o755)


def binary(src, path, destination=base):
    copy(src, path, destination)
    buf = sp.check_output(["ldd", str(src)], text=True)
    assert "not found" not in buf
    for lib in re.findall(r"(/[^ ()\n]+) \(0x", buf):
        copy(lib, lib, destination)


def prepare():
    import pwd

    assert not base.exists() and all(not (units / u).exists() for u in (work, sock, worker))
    assert Path("/opt/pineacam").resolve() == base.parent
    try:
        pwd.getpwnam(user)
    except KeyError:
        pass
    else:
        raise RuntimeError("account already exists")
    populate(base)
    sp.run(
        [
            "useradd",
            "--system",
            "--user-group",
            "--no-create-home",
            "--home-dir",
            "/work",
            "--shell",
            "/usr/sbin/nologin",
            user,
        ],
        check=True,
    )
    acct = pwd.getpwnam(user)
    for name, body in definitions(acct.pw_uid, acct.pw_gid).items():
        write(units / name, body)
    system("daemon-reload")
    print("runtime built", base, acct.pw_uid)


def populate(base):
    base.mkdir(mode=0o755)
    base.chmod(0o755)
    write(base / ".minicpm-isolated", "minicpm-shell-v1\n")
    (base / "work").mkdir(mode=0o755)
    binary("/bin/bash", "bin/bash", base)
    binary("/usr/bin/python3.10", "usr/bin/python3.10", base)
    (base / "usr/bin/python3").symlink_to("python3.10")
    (base / "usr/bin/python").symlink_to("python3.10")
    (base / "bin/sh").symlink_to("bash")
    for name in "cat head tail grep wc sort uniq tr cut sed awk printf seq date true false ls mkdir cp mv rm diff cmp tee base64 touch sleep expr basename dirname".split():
        src = shutil.which(name)
        if src:
            binary(src, "usr/bin/" + name, base)
    std = Path("/usr/lib/python3.10")
    shutil.copytree(
        std,
        base / "usr/lib/python3.10",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "test",
            "tests",
            "ensurepip",
            "venv",
            "idlelib",
            "dist-packages",
            "site-packages",
            "*.a",
        ),
        symlinks=True,
    )
    for file in (base / "usr/lib/python3.10/lib-dynload").glob("*.so"):
        lib = std / "lib-dynload" / file.name
        if lib.exists():
            binary(lib, str(lib), base)
    # No private /etc, procfs, devices, host home directories or system sockets inside the jail.
    for item in base.rglob("*"):
        if item.is_symlink():
            continue
        assert not item.stat().st_mode & 0o022 and item.stat().st_uid == 0
        if item.is_dir():
            item.chmod(0o755)


def definitions(uid, gid):
    return {
        work: f"""[Unit]
Description=MiniCPM job files
[Mount]
What=tmpfs
Where={base.as_posix()}/work
Type=tmpfs
Options=size=4m,nr_inodes=256,noexec,nosuid,nodev,mode=0700,uid={uid},gid={gid}
""",
        sock: """[Unit]
Description=MiniCPM local shell (private socket)
[Socket]
ListenStream=/run/minicpm-shell.sock
SocketMode=0660
SocketUser=root
SocketGroup=minicpm-go
Accept=yes
MaxConnections=1
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
""",
        worker: f"""[Unit]
Description=MiniCPM isolated terminal
Requires={work}
After={work}
[Service]
RootDirectory={base.as_posix()}
MountAPIVFS=no
WorkingDirectory=/work
User={user}
Group={user}
ExecStart=/bin/bash --noprofile --norc -c "exec /bin/runner"
StandardInput=socket
StandardOutput=socket
StandardError=null
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
LimitCORE=0
LimitNPROC=10
LimitNOFILE=48
LimitAS=80M
LimitCPU=5
LimitFSIZE=512K
RuntimeMaxSec=13s
TimeoutStopSec=1
KillMode=control-group
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallFilter=~@network-io @privileged @mount @module @reboot @swap @debug @raw-io @keyring @ipc
SystemCallFilter=pipe pipe2
SystemCallErrorNumber=EPERM
RestrictSUIDSGID=yes
RestrictRealtime=yes
LockPersonality=yes
""",
    }


def install():
    src = Path("native/runner50" if Path("native/runner50").exists() else "build/runner50").resolve(
        strict=True
    )
    assert src.stat().st_uid == 0 and src.read_bytes()[:4] == b"\x7fELF"
    dst = base / "bin/runner"
    binary(src, "bin/runner.next")
    (base / "bin/runner.next").replace(dst)
    print("installed", hashlib.sha256(dst.read_bytes()).hexdigest())
    system("start", work)
    system("start", sock)


def main(arg):
    if os.getuid() != 0 or not __debug__:
        raise SystemExit(2)
    os.umask(0o022)
    if arg == "--prepare":
        return prepare()
    assert (
        base.resolve() == base and (base / ".minicpm-isolated").read_text() == "minicpm-shell-v1\n"
    )
    if arg == "--install":
        install()
    elif arg == "--enable":
        system("enable", "--now", sock)
    elif arg == "--disable":
        system("disable", "--now", sock)
    else:
        raise SystemExit(2)


if __name__ == "__main__":
    main(sys.argv[1])
