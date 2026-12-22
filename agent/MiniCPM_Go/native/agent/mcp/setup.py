"""Deployment only. Runtime is C++ + Node, with the existing board node-guard."""

from pathlib import Path
import base64
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
BIN = Path("/opt/pineacam/minicpm-go")
ROOT = Path("/opt/pineacam/mcp51")
BACKUP = ROOT.with_name("mcp51.previous")
UNITS = Path("/etc/systemd/system")
BUNDLE_HASH = "f7b737f099b5d280e87118c7b61fe13798cbdc663ce5570d61827e33f4ff109f"
SOCKET = "minicpm-mcp.socket"
SERVICE = "minicpm-mcp@.service"
FILES = {
    SOCKET: """[Unit]
Description=MiniCPM Go local MCP transport
[Socket]
ListenStream=/run/minicpm-mcp.sock
SocketUser=root
SocketGroup=minicpm-go
SocketMode=0660
Accept=yes
MaxConnections=2
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
""",
    SERVICE: """[Unit]
Description=MiniCPM Go isolated Cordis MCP server
[Service]
WorkingDirectory=/opt/pineacam/mcp51
ExecStart=/opt/pineacam/minicpm-go/node-guard
StandardInput=socket
StandardOutput=socket
StandardError=null
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_SYS_CHROOT CAP_SETUID CAP_SETGID
UMask=0077
LimitCORE=0
RuntimeMaxSec=8
TimeoutStopSec=1
""",
}


def require(condition, message="Invalid package or deployment state"):
    if not condition:
        raise ValueError(message)


def verified(data, digest):
    require(hashlib.sha256(data).hexdigest() == digest, "Package hash mismatch")
    return data


def trusted(path):
    real = path.resolve(strict=True)
    st = real.stat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o6022, str(path))
    return real


def put(base, name, data, runtime=False):
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_@][a-zA-Z0-9_+@~./-]{0,420}", name))
    require(all(s and not s.startswith(".") for s in name.split("/")))
    dst = base / name
    dst.parent.mkdir(exist_ok=True, parents=True)
    with dst.open("xb") as f:
        f.write(data)
    if runtime:
        dst.chmod(0o444)


def stage(out, bundle, packages, runtime=False):
    if runtime:
        for path in [bundle, HERE / "registry.json", HERE / "server.mjs"]:
            trusted(path)
    policy = (HERE / "registry.json").read_bytes()
    require(len(policy) < 8192)
    cfg = json.loads(policy)
    require(cfg["enabled"] is True and 1 <= len(cfg["packages"]) <= 16)
    require(
        cfg["sessions"] and all(re.fullmatch(r"(?:\*|[0-9]{1,18})", v) for v in cfg["sessions"])
    )
    verified(bundle.read_bytes(), BUNDLE_HASH)
    seen = {"list"}
    with zipfile.ZipFile(bundle) as archive:
        for member in archive.namelist():
            if member.startswith("node_modules/") and not member.endswith("/"):
                put(out, member, archive.read(member), runtime)
        for grant in cfg["packages"]:
            name, file = grant["package"], grant["archive"]
            require(re.fullmatch(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]{0,63}", name))
            require(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,64}\.node\.json", file))
            require(grant["tools"])
            for tool in grant["tools"]:
                require(re.fullmatch(r"[a-z][a-z0-9_-]{0,45}", tool["name"]))
                require(tool["name"] not in seen and len(seen) <= 16)
                require(1 <= len(tool["description"].encode()) <= 350)
                require(
                    isinstance(tool["keywords"], list)
                    and all(0 < len(s) <= 64 for s in tool["keywords"])
                )
                seen.add(tool["name"])
            if file == "duration.node.json":
                raw = archive.read("builtins/" + file)
            else:
                path = packages / file
                if runtime:
                    trusted(path)
                require(path.stat().st_size <= 262144, "MCP archive exceeds 256 KiB")
                raw = path.read_bytes()
            require(len(raw) <= 262144)
            pkg = json.loads(verified(raw, grant["sha256"]))
            if pkg.get("format") == "pineacam.mcp.v3":
                # For reviewed npm transport packages only. This does not
                # extend the app's ordinary in-session package import limits.
                require(set(pkg) == {"packed", "format"})
                inflater = zlib.decompressobj()
                body = inflater.decompress(base64.b64decode(pkg["packed"], validate=True), 1048577)
                require(inflater.eof and not inflater.unused_data and len(body) <= 1048576)
                pkg = json.loads(body)
            else:
                require(len(raw) <= 48000)
            require(pkg["format"] in {"pineacam.node.v1", "pineacam.node.v2"})
            main = json.loads(pkg["files"]["package.json"])
            require(main["name"] == name and not main.get("scripts") and not main.get("bin"))
            entry = main.get("main", "index.js").removeprefix("./")
            require(entry in pkg["files"] and entry.endswith((".js", ".mjs", ".cjs")))
            trees = {"": pkg["files"]}
            if pkg["format"].endswith(".v2"):
                zd = zlib.decompressobj()
                npm = zd.decompress(base64.b64decode(pkg["npm"], validate=True), 524289)
                require(zd.eof and not zd.unused_data and len(npm) <= 524288)
                mods = json.loads(npm)
                require(1 <= len(mods) <= 24)
                for folder, files in mods.items():
                    require(folder.startswith("node_modules/") and len(folder) <= 240)
                    dep = json.loads(files["package.json"])
                    require(
                        dep["name"] == folder.split("node_modules/")[-1]
                        and not dep.get("bin")
                        and not dep.get("scripts")
                    )
                    require(not dep["name"].startswith(("@deepseek-ai/", "@dsh-go/")))
                    trees[folder + "/"] = files
            require(sum(len(files) for files in trees.values()) <= 288)
            for prefix, files in trees.items():
                for key, body in files.items():
                    require(
                        "node_modules" not in key.lower().split("/")
                        and isinstance(body, str)
                        and "\0" not in body
                    )
                    require(
                        key.lower().endswith(
                            (
                                ".js",
                                ".mjs",
                                ".cjs",
                                ".json",
                                "license",
                                "notice",
                                "licence",
                                ".md",
                                ".txt",
                                ".yml",
                            )
                        )
                    )
                    put(out, "plugins/" + name + "/" + prefix + key, body.encode(), runtime)
    put(out, "node_host.mjs", (HERE / "server.mjs").read_bytes(), runtime)
    put(out, "registry.json", policy, runtime)
    put(out, "mcp51.marker", b"pineacam-mcp51\n", runtime)


def system(*args):
    subprocess.run(["systemctl", *args], check=True)


def owned_release(path):
    require(
        path.resolve(strict=True) == path
        and path.stat().st_uid == 0
        and not path.stat().st_mode & 0o022
    )
    require(trusted(path / "mcp51.marker").read_bytes() == b"pineacam-mcp51\n")
    for name in ("registry.json", "node_host.mjs", "node"):
        trusted(path / name)


def exchange(left, right):
    # Atomically swap whole prepared releases. A concurrent reader sees
    # one coherent tree. No recursive deletion of a previous deployment.
    import ctypes

    fn = ctypes.CDLL(None, use_errno=True).renameat2
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def rotate(prepared=None):
    owned_release(ROOT)
    archive = None
    if prepared is None:
        owned_release(BACKUP)
    else:
        owned_release(prepared)
        if os.path.lexists(BACKUP):
            owned_release(BACKUP)
            archive = BACKUP.with_name("mcp51.archive-" + secrets.token_hex(8))
            require(not os.path.lexists(archive))
            BACKUP.rename(archive)
            print("retained earlier backup", archive)
        prepared.rename(BACKUP)
    try:
        exchange(ROOT, BACKUP)
    except Exception:
        # The active release is unchanged. Preserve the old backup as well.
        if prepared is not None:
            BACKUP.rename(prepared)
            if archive is not None:
                archive.rename(BACKUP)
        raise
    print("active release", ROOT, "rollback", BACKUP)


def install(upgrade=False):
    os.umask(0o022)
    require(ROOT.parent.resolve(strict=True) == ROOT.parent)
    if not upgrade:
        require(not os.path.lexists(ROOT))
        require(all(not os.path.lexists(UNITS / name) for name in FILES))
    trusted(BIN / "node-guard")
    bundle = Path("/maixapp/apps/minicpm_go/node_bundle.zip")
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix=".mcp51-") as name:
        out = Path(name) / "release"
        stage(out, bundle, PROJECT / "examples", True)
        loader = Path("/lib/ld-linux-aarch64.so.1")
        paths = [(BIN / "node", "node"), (loader, "lib/" + loader.name)]
        for lib in (
            "libdl.so.2",
            "libstdc++.so.6",
            "libm.so.6",
            "libgcc_s.so.1",
            "libpthread.so.0",
            "libc.so.6",
        ):
            paths.append((Path("/lib/aarch64-linux-gnu") / lib, "lib/aarch64-linux-gnu/" + lib))
        for src, rel in paths:
            dst = out / rel
            dst.parent.mkdir(exist_ok=True, parents=True)
            os.link(trusted(src), dst)
        for file in out.rglob("*"):
            st = file.stat()
            require(not file.is_symlink() and st.st_uid == 0 and not (st.st_mode & 0o022))
        if upgrade:
            rotate(out)
            return
        out.rename(ROOT)
    try:
        for unit, body in FILES.items():
            with (UNITS / unit).open("x", encoding="utf-8") as f:
                f.write(body)
        system("daemon-reload")
        system("enable", "--now", SOCKET)
    except Exception:
        # No existing files overwritten. Keep staging for diagnosis.
        print("MCP activation incomplete. Check unit state before retrying.", file=sys.stderr)
        raise
    print("installed", ROOT, SOCKET)


def main():
    require(len(sys.argv) == 2 and os.geteuid() == 0)
    opt = sys.argv[1]
    if opt == "--install" or (opt == "--sync" and not os.path.lexists(ROOT)):
        install()
        return
    owned_release(ROOT)
    for unit, body in FILES.items():
        require(trusted(UNITS / unit).read_text() == body)
    if opt == "--sync":
        # A normal reinstall must never silently replace a local grant policy
        # or reactivate a deliberately stopped socket.
        if (
            trusted(ROOT / "registry.json").read_bytes()
            != trusted(HERE / "registry.json").read_bytes()
        ):
            print("MCP: keeping administrator-managed release and grants")
            return
        if trusted(ROOT / "node_host.mjs").read_bytes() == trusted(
            HERE / "server.mjs"
        ).read_bytes() and trusted(ROOT / "node").samefile(trusted(BIN / "node")):
            print("MCP: current release kept")
            return
        install(upgrade=True)
    elif opt == "--upgrade":
        install(upgrade=True)
    elif opt == "--restore":
        rotate()
    elif opt == "--enable":
        system("enable", "--now", SOCKET)
    elif opt == "--disable":
        system("disable", "--now", SOCKET)
    else:
        raise ValueError("Use --install, --sync, --upgrade, --restore, --enable or --disable")


if __name__ == "__main__":
    main()
