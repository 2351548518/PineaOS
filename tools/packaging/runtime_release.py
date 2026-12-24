"""Build the redistributable runtime from fixed inputs, never from a live installation."""

import hashlib
import io
import json
from pathlib import Path
import runpy
import tarfile
import tempfile
import zipfile
import zlib

import pinea_components as ext

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GO = ROOT / "agent/MiniCPM_Go"
MCP = GO / "native/agent/mcp"
BUILD = ROOT / "build/public"
LOCK = HERE / "runtime_inputs.json"


def read(name, sha):
    p = BUILD / "extras" / name
    if p.is_symlink() or p.resolve().parent != (BUILD / "extras").resolve():
        raise ValueError(name)
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("Unapproved build input: " + name)
    return raw


def deb(raw):
    """Read just the data member from an authenticated Jammy archive, never run dpkg scripts."""
    import zstandard

    if raw[:8] != b"!<arch>\n":
        raise ValueError("Expected Debian archive")
    pos = 8
    while pos + 60 <= len(raw):
        member = raw[pos : pos + 16].strip()
        size = int(raw[pos + 48 : pos + 58])
        pos += 60
        if member.startswith(b"data.tar."):
            content = raw[pos : pos + size]
            if member.endswith(b".zst"):
                with zstandard.ZstdDecompressor().stream_reader(content) as reader:
                    content = reader.read(16 * 1024 * 1024)
            return tarfile.open(fileobj=io.BytesIO(content))
        pos += size + size % 2
    raise ValueError("No data member")


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), data)
    return out.getvalue()


def firmware(put, config):
    lib = "usr/lib/aarch64-linux-gnu/"
    targets = {
        "usr/bin/bluealsa": ext.BT + "bluealsa",
        "etc/alsa/conf.d/20-bluealsa.conf": "etc/alsa/conf.d/20-pinea-bluealsa.conf",
        "etc/dbus-1/system.d/bluealsa.conf": "etc/dbus-1/system.d/pinea-bluealsa.conf",
        lib + "liblua5.3.so.0.0.0": ext.BACKEND + "lib/liblua5.3.so.0",
        lib + "libspeexdsp.so.1.5.0": ext.BACKEND + "lib/libspeexdsp.so.1",
    }
    for name, suffix in zip(ext.BT_LIBS, ("", "", ".19.6", ".0.2", ".0.2", ".3.0"), strict=True):
        src = lib + ("alsa-lib/" if name.startswith("libasound") else "") + name + suffix
        targets[src] = ext.BT + "lib/" + name
    docs = {"inputs.json": LOCK.read_bytes()}
    for pkg, (_, _, file, checksum) in config["debs"].items():
        with deb(read(file, checksum)) as tar:
            for item in tar:
                if not item.isfile():
                    continue
                name = item.name.removeprefix("./")
                if name in targets:
                    put(
                        targets.pop(name),
                        tar.extractfile(item).read(),
                        0o755 if name == "usr/bin/bluealsa" else 0o644,
                    )
                elif name == "usr/share/doc/" + pkg + "/copyright":
                    docs["copyright/" + pkg] = tar.extractfile(item).read()
        if "copyright/" + pkg not in docs:
            raise ValueError("Missing notices for " + pkg)
    if targets:
        raise ValueError("Missing library " + str(targets))
    with deb(read("base-files.deb", config["licenses"][1])) as tar:
        for lic in ("Apache-2.0", "GPL-2", "GPL-3", "LGPL-2", "LGPL-2.1", "LGPL-3"):
            docs["common-licenses/" + lic] = tar.extractfile(
                "./usr/share/common-licenses/" + lic
            ).read()
    for src, sha in config["sources"].items():
        name = Path(src).name
        docs["sources/" + name] = read(name, sha)
    put(ext.BACKEND + "notices.zip", archive(docs))


def modules():
    return {
        "pinea_register.py": ROOT / "services/o5-board-status/configure.py",
        "pinea_sandbox.py": GO / "tools/install_shell.py",
        "pinea_components.py": HERE / "pinea_components.py",
    }


def check_art(sheet, renderer):
    expected = b"PET2" + zlib.crc32(renderer.replace(b"\r\n", b"\n")).to_bytes(4, "little")
    if sheet[:8] != expected:
        raise ValueError("Regenerate PET2 with assets/pets/bake.py for the current renderer")


def assemble(put):
    config = json.loads(LOCK.read_bytes())
    for name, sha in config["digests"].items():
        put(ext.APP + name, read(name, sha))
    sheet = read("buddy_cat.rgbz", config["digests"]["buddy_cat.rgbz"])
    for renderer in (
        GO / "app/companions/buddy_cat.py",
        ROOT / "desktop/PineaDesk/app/buddy_cat.py",
    ):
        check_art(sheet, renderer.read_bytes())
    put(ext.DESK + "buddy_cat.rgbz", sheet)
    put(ext.APP + "node_host.mjs", GO / "app/addons/node/node_host.mjs")
    node = runpy.run_path(str(GO / "tools/node_setup.py"))["ensure"](download=False)
    with tarfile.open(node) as tar:
        top = node.name.removesuffix(".tar.xz")
        put(ext.BACKEND + "node", tar.extractfile(top + "/bin/node").read(), 0o755)
        put(ext.BACKEND + "NODE-LICENSE", tar.extractfile(top + "/LICENSE").read())
    for prog in ("node-guard", "shell-runner"):
        put(ext.BACKEND + prog, BUILD / prog, 0o755)
    setup = runpy.run_path(str(MCP / "setup.py"))
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "mcp"
        setup["stage"](folder, BUILD / "extras/node_bundle.zip", GO / "examples")
        put(
            ext.BACKEND + "mcp-runtime.zip",
            archive(
                {
                    p.relative_to(folder).as_posix(): p.read_bytes()
                    for p in folder.rglob("*")
                    if p.is_file()
                }
            ),
        )
    shell = runpy.run_path(str(GO / "tools/install_shell.py"))
    units = shell["definitions"](0, 0)
    if "RootDirectory=/opt/pineacam/agentshell\n" not in units[shell["worker"]]:
        raise ValueError("Expected a Linux shell root")
    del units[shell["work"]]  # mount ownership is resolved on the receiving device
    units.update(setup["FILES"])
    remote = runpy.run_path(str(GO / "tools/install_mcp.py"))
    put(ext.REMOTE + "/remote.mjs", MCP / "remote.mjs")
    put(ext.POLICY, MCP / "remote-policy.json")
    put(ext.REMOTE + "/mcp52.marker", remote["MARK"])
    units.update({p.name: body.decode() for p, body in remote["CONTENTS"].items()})
    for name, body in {**units, **ext.DROPINS}.items():
        put(ext.UNIT + name, body.encode())
    for name in ("pinea-bluealsa.service", "pineacam-board-status.service"):
        put(ext.UNIT + name, ROOT / "system/services" / name)
    for name in ("board_status.py", "tool.json"):
        put(ext.STATUS + name, ROOT / "services/o5-board-status" / name)
    for name in ("95-pinea-speaker.conf", "98-pinea-bt.conf"):
        put("etc/alsa/conf.d/" + name, ROOT / "system/config" / name)
    firmware(put, config)
