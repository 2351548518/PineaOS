"""Install trusted remote MCP transport without enabling or contacting a service."""

import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

SRC = Path(__file__).resolve().parents[1] / "native/agent/mcp"
DEST = Path("/opt/pineacam/mcp52")
NODE = Path("/opt/pineacam/minicpm-go/node")
UNITS = Path("/etc/systemd/system")
NAME = "minicpm-mcp-remote.socket"
USER = "minicpm-remote"
MARK = b"pineacam-remote-mcp-52\n"
SOCKET = """[Unit]
Description=MiniCPM Go explicitly authorized remote MCP
[Socket]
ListenStream=/run/minicpm-mcp-remote.sock
Accept=yes
SocketMode=0660
SocketUser=root
SocketGroup=minicpm-go
MaxConnections=2
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
"""
SERVICE = """[Unit]
Description=MiniCPM Go one authorized remote MCP request
[Service]
User=minicpm-remote
Group=minicpm-remote
WorkingDirectory=/opt/pineacam/mcp52
ExecStart=/opt/pineacam/minicpm-go/node --permission --allow-fs-read=/opt/pineacam/mcp52 --no-addons --jitless --no-warnings --max-old-space-size=20 --max-semi-space-size=1 --v8-pool-size=1 /opt/pineacam/mcp52/remote.mjs
Environment=UV_THREADPOOL_SIZE=1 MALLOC_ARENA_MAX=1
UnsetEnvironment=NODE_OPTIONS NODE_PATH NODE_EXTRA_CA_CERTS NODE_TLS_REJECT_UNAUTHORIZED SSLKEYLOGFILE
StandardInput=socket
StandardOutput=socket
StandardError=null
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_INET AF_UNIX
RestrictSUIDSGID=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
InaccessiblePaths=-/var/lib/minicpm-go -/var/lib/minicpm-go-ui -/maixapp -/run/pineadesk
UMask=0077
LimitCORE=0
LimitNOFILE=48
LimitNPROC=32
LimitCPU=4
RuntimeMaxSec=12
TimeoutStopSec=1
"""
CONTENTS = {UNITS / NAME: SOCKET.encode(), UNITS / "minicpm-mcp-remote@.service": SERVICE.encode()}


def require(value, reason="Unexpected MCP installation state"):
    if not value:
        raise ValueError(reason)


def trusted(path):
    st = path.lstat()
    require(
        path.resolve() == path
        and stat.S_ISREG(st.st_mode)
        and st.st_uid == 0
        and not st.st_mode & 0o6022,
        str(path),
    )
    return path


def put(path, body, mode=0o644):
    temp = path.with_name(".mcp52-" + secrets.token_hex(10))
    with temp.open("xb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    temp.chmod(mode)
    temp.replace(path)


def system(*args):
    subprocess.run(["systemctl", *args], check=True)


def sync():
    trusted(NODE)
    body = trusted(SRC / "remote.mjs").read_bytes()
    default = trusted(SRC / "remote-policy.json").read_bytes()
    require(
        json.loads(default) == {"enabled": False, "servers": {}},
        "A new install must start disabled",
    )
    if not os.path.lexists(DEST):
        require(all(not os.path.lexists(p) for p in CONTENTS))
        require(DEST.parent.resolve(strict=True) == DEST.parent)
        DEST.mkdir(0o755)
        put(DEST / "mcp52.marker", MARK)
    checked()
    # Do not overwrite another application's service or revive a disabled socket.
    for unit, data in CONTENTS.items():
        if os.path.lexists(unit):
            require(trusted(unit).read_bytes() == data)
    if not os.path.lexists(DEST / "remote-policy.json"):
        put(DEST / "remote-policy.json", default)
    else:
        trusted(DEST / "remote-policy.json")
    script = DEST / "remote.mjs"
    if os.path.lexists(script):
        previous = trusted(script).read_bytes()
        if previous != body:
            backup = DEST / "remote.previous"
            if os.path.lexists(backup):
                trusted(backup)
            put(backup, previous, 0o600)
            put(script, body)
    else:
        put(script, body)
    for unit, data in CONTENTS.items():
        if not unit.exists():
            put(unit, data)
    system("daemon-reload")
    print("Remote MCP transport installed. Policy and socket state preserved. No requests sent.")


def checked():
    require(
        DEST.resolve(strict=True) == DEST
        and DEST.stat().st_uid == 0
        and not DEST.stat().st_mode & 0o022
    )
    require(trusted(DEST / "mcp52.marker").read_bytes() == MARK)


def enable():
    import pwd

    path = trusted(DEST / "remote-policy.json")
    require(path.stat().st_size <= 32768)
    config = json.loads(path.read_bytes())
    require(
        config.get("enabled") is True and isinstance(config.get("servers"), dict),
        "No remote grant enabled",
    )
    hosts = [(key, s) for key, s in config["servers"].items() if s.get("enabled") is True]
    require(hosts, "No authorized remote servers")
    for key, server in hosts:
        require(
            re.fullmatch("[a-z][a-z0-9_-]{0,28}", key)
            and server.get("sessions")
            and server.get("tools")
        )
        require(
            all(
                isinstance(s, str) and re.fullmatch("[1-9][0-9]{0,17}", s)
                for s in server["sessions"]
            )
        )
        require(not any(k in server for k in ("headers", "command", "token", "key", "password")))
        if server.get("bearer") is True:
            secret = trusted(DEST / ("secret." + key))
            require(
                secret.stat().st_nlink == 1
                and 8 <= secret.stat().st_size <= 2048
                and not secret.stat().st_mode & 0o007
            )
    try:
        pwd.getpwnam(USER)
    except KeyError:
        subprocess.run(
            [
                "useradd",
                "--system",
                "--user-group",
                "--no-create-home",
                "--home-dir",
                "/nonexistent",
                "--shell",
                "/usr/sbin/nologin",
                USER,
            ],
            check=True,
        )
    account = pwd.getpwnam(USER)
    import grp

    require(
        account.pw_dir == "/nonexistent"
        and account.pw_shell == "/usr/sbin/nologin"
        and account.pw_uid > 0
        and account.pw_gid > 0
        and account.pw_gid == grp.getgrnam(USER).gr_gid
    )
    files = [path] + [DEST / ("secret." + key) for key, s in hosts if s.get("bearer") is True]
    for p in files:
        require(trusted(p).stat().st_nlink == 1)
        os.chown(p, 0, account.pw_gid)
        p.chmod(0o640)
    system("enable", "--now", NAME)


def main():
    require(os.geteuid() == 0 and len(sys.argv) == 2)
    os.umask(0o022)
    command = sys.argv[1]
    if command == "--sync":
        sync()
        return
    checked()
    for p, data in CONTENTS.items():
        require(trusted(p).read_bytes() == data)
    if command == "--disable":
        system("disable", "--now", NAME)
    elif command == "--enable":
        enable()
    elif command == "--restore":
        prior = trusted(DEST / "remote.previous")
        system("disable", "--now", NAME)
        put(DEST / "remote.mjs", prior.read_bytes())
    else:
        raise ValueError("Choose --sync, --enable, --disable or --restore")


if __name__ == "__main__":
    main()
