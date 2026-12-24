"""Extra components for the PineaCAM installer. No private files are build inputs."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

APP = "maixapp/apps/minicpm_go/"
DESK = "maixapp/apps/pinea_desk/"
BACKEND = "opt/pineacam/minicpm-go/"
BT = "opt/pineacam/bluetooth/"
STATUS = "opt/pineacam/o5-board-status/"
SHELL = "opt/pineacam/agentshell"
MCP = "opt/pineacam/mcp51"
REMOTE = "opt/pineacam/mcp52"
UNIT = "etc/systemd/system/"
MOUNT = UNIT + "opt-pineacam-agentshell-work.mount"
PROFILE = "root/o5_config.json"
TEMPLATE = "maixapp/modelbest/current/apps/map_omni_cam2/config.example.json"
TOOL = STATUS + "tool.json"
MODULES = {"pinea_components.py", "pinea_sandbox.py", "pinea_register.py"}
WANTS = (
    "minicpm-shell.socket",
    "minicpm-mcp.socket",
    "pinea-bluealsa.service",
    "pineacam-board-status.service",
)
REMOTE_SOCKET = "minicpm-mcp-remote.socket"
TEMPLATES = ("minicpm-mcp@.service", "minicpm-mcp-remote@.service", "minicpm-shell@.service")
UNITS = (*WANTS, REMOTE_SOCKET, *TEMPLATES)
POLICY = REMOTE + "/remote-policy.json"
PINNED = {
    APP + "voice.wav": "d9debf2df66bc08e9813ab0f9defc36be9c1cfc3fa2038db8700c57556a3ba85",
    APP + "companion54.rgbz": "8645794d744151b329c3443590e0758dee5ed1338f5e49b2da2188b83270054d",
    APP + "buddy_cat.rgbz": "af68039abf07c0148ec3ac6177c0cd138e4bbb8cd73ee945a72b528d32a0cb4f",
    APP + "node_bundle.zip": "f7b737f099b5d280e87118c7b61fe13798cbdc663ce5570d61827e33f4ff109f",
    BACKEND + "node": "b8f5804352b9aa4f85b08680b5f0f9d98b3fa1f8962ba6666b81bc9d4e1bc04d",
    APP + "_ambient_frame.so": "031b4631a2abb02a32680fbb78faf710ebbdfae4837c11debffff8c507609bd5",
    APP + "_ambient_isp.so": "ebc272c2465c71e91f5b82de444084768e1496d72c1c5bcf50bce4ecb931842c",
}
PINNED[DESK + "buddy_cat.rgbz"] = PINNED[APP + "buddy_cat.rgbz"]
BT_LIBS = (
    "libasound_module_pcm_bluealsa.so",
    "libasound_module_ctl_bluealsa.so",
    "libbluetooth.so.3",
    "libldacBT_abr.so.2",
    "libldacBT_enc.so.2",
    "libsbc.so.1",
)
DROPINS = {
    "tee-supplicant.service.d/80-pineadesk-hardware.conf": "[Unit]\nAfter=systemd-udev-trigger.service\nConditionPathExistsGlob=/dev/teepriv[0-9]*\n",
    "networkd-dispatcher.service.d/80-pineadesk-hardware.conf": "[Unit]\nAfter=systemd-networkd.service\nConditionPathExists=/run/systemd/netif/state\n"
    "[Service]\nExecStart=\nExecStart=/usr/bin/python3.10 -s /usr/bin/networkd-dispatcher $networkd_dispatcher_args\n",
}
FILES = {
    *PINNED,
    *(UNIT + n for n in (*UNITS, *DROPINS)),
    *(BT + "lib/" + n for n in BT_LIBS),
    BT + "bluealsa",
    *(
        BACKEND + n
        for n in (
            "shell-runner",
            "node-guard",
            "NODE-LICENSE",
            "mcp-runtime.zip",
            "lib/liblua5.3.so.0",
            "lib/libspeexdsp.so.1",
            "notices.zip",
        )
    ),
    APP + "node_host.mjs",
    TOOL,
    STATUS + "board_status.py",
    POLICY,
    REMOTE + "/remote.mjs",
    REMOTE + "/mcp52.marker",
    "etc/dbus-1/system.d/pinea-bluealsa.conf",
    *(
        "etc/alsa/conf.d/" + n
        for n in ("20-pinea-bluealsa.conf", "95-pinea-speaker.conf", "98-pinea-bt.conf")
    ),
}
GENERATED = (SHELL, MCP, MOUNT)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def trusted(path):
    st = path.lstat()
    require(
        path.is_file() and not path.is_symlink() and st.st_uid == 0 and not st.st_mode & 0o6022,
        f"unsafe file: {path}",
    )
    return path


def shell_account(create=False):
    import pwd
    import grp

    name = "minicpm-shell"
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        if not create:
            return None
        subprocess.run(
            [
                "useradd",
                "--system",
                "--user-group",
                "--no-create-home",
                "--home-dir",
                "/work",
                "--shell",
                "/usr/sbin/nologin",
                name,
            ],
            check=True,
            timeout=20,
        )
        user = pwd.getpwnam(name)
    group = grp.getgrnam(name)
    require(
        0 < user.pw_uid < 1000
        and user.pw_dir == "/work"
        and user.pw_shell == "/usr/sbin/nologin"
        and group.gr_gid == user.pw_gid
        and not group.gr_mem
        and os.getgrouplist(name, user.pw_gid) == [user.pw_gid],
        "unexpected shell account",
    )
    return user


def check_device():
    shell_account()
    maix = Path("/usr/local/lib/python3.13/site-packages/maix/_maix.so")
    require(
        digest(trusted(maix)) == "881dbf5b09e61b1f8457f4019884874e149cce0d784ecc31f88053d07c01b018",
        "ambient camera bridge requires the original 1.1.12 MaixPy build",
    )
    for name in ("/usr/bin/python3.10", "/bin/bash", "/usr/bin/ldd", "/lib/ld-linux-aarch64.so.1"):
        trusted(Path(name).resolve(strict=True))
    require(
        __debug__ and Path("/usr/lib/python3.10").is_dir(),
        "standard firmware Python required, do not use -O",
    )
    for s in ("minicpm-mcp", "minicpm-shell", "minicpm-mcp-remote"):
        require(not os.path.lexists("/run/" + s + ".sock"), "socket in use: " + s)
    require(
        not Path("/etc/systemd/system/sockets.target.wants/" + REMOTE_SOCKET).is_symlink(),
        "conflicting remote MCP activation",
    )


def profile_bytes(path):
    if not os.path.lexists(path):
        return None
    trusted(path)
    st = path.stat()
    require(st.st_size <= 1048576 and st.st_nlink == 1, "unsupported Harness config")
    return path.read_bytes()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def configure(inst, register, write):
    """Never distribute a config. Merge one local tool or leave existing grants alone."""
    profile = inst.root / PROFILE
    inst.guard(profile)
    template = inst.root / TEMPLATE
    original = profile_bytes(profile)
    if original is None and not template.is_file():
        print("Official O5 not present. Skipping optional tool registration.")
        return
    tool = json.loads((inst.root / TOOL).read_bytes())
    try:
        doc = json.loads(original if original is not None else template.read_bytes())
        if not register(doc, tool):
            print("Existing O5 status tool retained.")
            return
    except (AttributeError, KeyError, TypeError, ValueError):
        print("Incompatible O5 settings. Kept existing configuration. Board status remains local.")
        return
    new = encode(doc)
    record = {
        "had_file": original is not None,
        "tool": tool,
        "hash": hashlib.sha256(new).hexdigest(),
    }
    if original is not None:
        write(inst.state / "o5.before", original)
    write(inst.state / "o5.change", encode(record))
    require(profile_bytes(profile) == original, "O5 configuration changed")
    write(profile, new, replace=original is not None)


def undo_tool(inst, write):
    record = inst.state / "o5.change"
    if not record.exists():
        return
    profile = inst.root / PROFILE
    inst.guard(profile)
    current = profile_bytes(profile)
    if current is None:
        return
    info = json.loads(record.read_bytes())
    if hashlib.sha256(current).hexdigest() == info["hash"]:
        restored = (inst.state / "o5.before").read_bytes() if info["had_file"] else None
    else:
        try:
            config = json.loads(current)
            tools = config["tools"]["custom"]["http"]
            if not isinstance(tools, list) or tools.count(info["tool"]) != 1:
                return
            tools.remove(info["tool"])
            restored = encode(config)
        except (KeyError, TypeError, ValueError):
            print("Kept edited O5 profile. Check get_board_status manually.")
            return
    require(profile_bytes(profile) == current, "concurrent O5 settings change")
    if restored is None:
        profile.unlink()
    else:
        write(profile, restored, replace=True)


def describe(path):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    require(
        info.st_uid == 0 and (path.is_symlink() or not mode & 0o6022),
        f"unsafe generated file {path.name}",
    )
    if path.is_symlink():
        return ["link", os.readlink(path)]
    if path.is_dir():
        return ["directory", mode]
    require(path.is_file(), "unexpected special file")
    return ["file", mode, digest(path)]


def make_mcp(root, directory):
    directory.mkdir(mode=0o755)
    with zipfile.ZipFile(root / BACKEND / "mcp-runtime.zip") as z:
        require(
            len(z.infolist()) < 320 and sum(x.file_size for x in z.infolist()) < 8 * 1024**2,
            "invalid MCP archive",
        )
        for member in z.infolist():
            name = member.filename
            require(
                re.fullmatch(r"[A-Za-z0-9@_+~./-]{1,420}", name)
                and all(s and not s.startswith(".") for s in name.split("/"))
                and (
                    name in {"node_host.mjs", "registry.json", "mcp51.marker"}
                    or name.startswith(("plugins/", "node_modules/"))
                ),
                "invalid MCP entry",
            )
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                f.write(z.read(member))
            path.chmod(0o444)
    require((directory / "mcp51.marker").read_bytes() == b"pineacam-mcp51\n", "invalid MCP marker")
    os.link(trusted(root / BACKEND / "node"), directory / "node")
    for lib in [
        "ld-linux-aarch64.so.1",
        *(
            "aarch64-linux-gnu/" + name
            for name in (
                "libdl.so.2",
                "libstdc++.so.6",
                "libm.so.6",
                "libgcc_s.so.1",
                "libpthread.so.0",
                "libc.so.6",
            )
        ),
    ]:
        source = trusted((root / "lib" / lib).resolve(strict=True))
        dst = directory / "lib" / lib
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dst)
        dst.chmod(0o755)


def generate(inst, write):
    import pinea_sandbox as shell
    from pinea_register import register

    account = shell_account(create=True)
    config = shell.definitions(account.pw_uid, account.pw_gid)
    with tempfile.TemporaryDirectory(
        dir=inst.root / "opt/pineacam", prefix=".pinea-build-"
    ) as folder:
        temp = Path(folder)
        shell.populate(temp / "shell")
        shell.binary(inst.root / BACKEND / "shell-runner", "bin/runner", temp / "shell")
        make_mcp(inst.root, temp / "local")
        mount = temp / "work.mount"
        write(mount, config[shell.work].encode(), 0o644)
        items = {SHELL: temp / "shell", MCP: temp / "local", MOUNT: mount}
        index = {}
        for name, base in items.items():
            for p in [base, *sorted(base.rglob("*"))]:
                index[(Path(name) / p.relative_to(base)).as_posix()] = describe(p)
        write(inst.state / "generated.json", encode(index))
        for name, source in items.items():
            target = inst.root / name
            require(not os.path.lexists(target), f"destination appeared: {name}")
            if name == MOUNT:
                write(target, source.read_bytes(), 0o644)
            else:
                source.rename(target)
    configure(inst, register, write)


def generated(inst, remove=False):
    index = inst.state / "generated.json"
    if not os.path.lexists(index) and remove:
        return
    entries = json.loads(trusted(index).read_bytes())
    require(set(GENERATED) <= entries.keys(), "missing runtime ledger")
    for name in sorted(entries, key=lambda k: -len(Path(k).parts)):
        require(
            (name in GENERATED or name.startswith((SHELL + "/", MCP + "/")))
            and all(s not in ("", ".", "..") for s in name.split("/")),
            "invalid runtime ledger",
        )
        path = inst.root / name
        inst.guard(path)
        if remove and not os.path.lexists(path):
            continue
        if name == SHELL + "/work" and os.path.ismount(path):
            require(not remove, "shell still active")
            continue
        if describe(path) != entries[name]:
            require(remove, "modified runtime file: " + name)
            print("Keeping modified runtime file:", name)
        elif remove:
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif not any(path.iterdir()):
                path.rmdir()


def policy_ok(data):
    return json.loads(data) == {"enabled": False, "servers": {}}
