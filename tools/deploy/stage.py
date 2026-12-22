"""Export a local deployment tree. Never install, connect or start services."""

import argparse
from configparser import ConfigParser, Error as ConfigError
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import struct
import tomllib


ROOT = Path(__file__).resolve().parents[2]


def local_path(path):
    """Reject links and Windows junctions, including those above the target."""
    path = Path(path).absolute()
    if ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError(f"Use a local path without '..': {path}")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"Unexpected link or reparse point: {part}")
    return path


def relative(name):
    if any(
        not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", p) or p.endswith(".")
        for p in name.split("/")
    ):
        raise ValueError(f"Invalid staging path: {name!r}")
    return name


def read(path):
    path = local_path(path)
    if not path.is_file():
        raise ValueError(f"Missing regular file: {path}")
    return path.read_bytes()


def check_arm64(data, name):
    """Require a Linux ELF64 executable with a file-backed executable entry."""
    if len(data) < 64 or data[:7] != b"\x7fELF\x02\x01\x01" or data[7] not in (0, 3):
        raise ValueError(f"Not a little-endian ELF64 file: {name}")
    kind, machine, version, entry, phoff = struct.unpack_from("<HHIQQ", data, 16)
    size, stride, count = struct.unpack_from("<HHH", data, 52)
    if (
        kind not in (2, 3)
        or machine != 183
        or version != 1
        or size != 64
        or not entry
        or stride != 56
        or phoff < 64
        or phoff + count * stride > len(data)
    ):
        raise ValueError(f"Invalid AArch64 executable: {name}")
    executable = False
    for i in range(count):
        tag, flags, offset, start, _, length, memory = struct.unpack_from(
            "<IIQQQQQ", data, phoff + i * stride
        )
        if tag == 1:
            if offset + length > len(data) or length > memory:
                raise ValueError(f"Invalid ELF segment: {name}")
            if flags & 1 and start <= entry < start + length:
                executable = True
    if not executable:
        raise ValueError(f"Missing executable ELF entry: {name}")


def build_tree(root=ROOT, *, hardware=False, bin_dir=None):
    """Read and validate all payloads before touching the destination."""
    if bin_dir is not None and not hardware:
        raise ValueError("--bin-dir requires --hardware")
    layout = tomllib.loads(read(root / "system/layout.toml").decode())
    tree = {}
    names = set()

    def add(path, data, mode=0o644):
        key = relative(path).casefold()
        if key in names or key == "sha256sums":
            raise ValueError(f"Duplicate staging path: {path}")
        names.add(key)
        tree[path] = (data, mode)

    for source, target in layout["legacy"].items():
        if not source.startswith(("system/services/", "system/config/")):
            raise ValueError(f"Unexpected legacy source: {source}")
        add(target, read(root / relative(source)))
    for name in layout["status"]["files"]:
        path = "services/o5-board-status/" + relative(name)
        add(path, read(root / path), 0o755 if name == "install.sh" else 0o644)
    if hardware:
        units = tomllib.loads(read(root / "system/units.toml").decode())
        config = layout["hardware"]
        if config["units"] not in ("etc/systemd/system", "usr/lib/systemd/system"):
            raise ValueError("Refusing an unexpected systemd unit directory")
        binaries = Path(bin_dir) if bin_dir is not None else root / relative(config["binaries"])
        for key in config["names"]:
            program = "pinea-" + relative(key)
            for extension, group in (("service", "optional"), ("socket", "sockets")):
                filename = program + "." + extension
                source = units[group][key]
                if source != "system/services/" + filename:
                    raise ValueError(f"Unexpected unit path for {key}: {source}")
                unit = read(root / source)
                parser = ConfigParser(interpolation=None)
                parser.read_string(unit.decode())
                if extension == "service":
                    command = parser.get("Service", "ExecStart")
                    if (
                        command != "/usr/local/libexec/pinea/" + program
                        or parser.get("Unit", "Requires") != program + ".socket"
                    ):
                        raise ValueError(f"Unit and binary disagree: {filename}")
                    payload = read(binaries / program)
                    check_arm64(payload, program)
                    add("rootfs" + command, payload, 0o755)
                elif parser.get("Socket", "ListenStream") != "/run/" + program + ".sock":
                    raise ValueError(f"Unexpected socket for {filename}")
                add("rootfs/" + config["units"] + "/" + filename, unit)
    sums = "".join(
        f"{sha256(data).hexdigest()}  {path}\n" for path, (data, _) in sorted(tree.items())
    )
    tree["SHA256SUMS"] = (sums.encode(), 0o644)
    return tree


def verify_tree(directory, tree):
    directory = local_path(directory)
    expected = {Path(name) for name in tree}
    expected |= {parent for path in expected for parent in path.parents if parent != Path(".")}
    pending = [directory]
    while pending:
        for path in pending.pop().iterdir():
            local_path(path)
            relative_path = path.relative_to(directory)
            if relative_path not in expected:
                raise ValueError(f"Unexpected staged path: {path}")
            expected.remove(relative_path)
            name = relative_path.as_posix()
            if name not in tree:
                pending.append(path)
                continue
            data, mode = tree[name]
            if read(path) != data:
                raise ValueError(f"File content mismatch: {path}")
            if os.name != "nt" and stat.S_IMODE(path.stat().st_mode) != mode:
                raise ValueError(f"File permission mismatch: {path}")
    if expected:
        raise ValueError(f"Missing staged path: {min(expected)}")


def export(directory, tree):
    directory = local_path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("Refusing a nonempty destination")
    for name, (data, mode) in tree.items():
        target = local_path(directory / relative(name))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(data)
        target.chmod(mode)
    verify_tree(directory, tree)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New or empty local directory")
    parser.add_argument(
        "--hardware", action="store_true", help="Include opt-in ARM64 services in rootfs/"
    )
    parser.add_argument("--bin-dir", type=Path, help="Local ARM64 release directory for --hardware")
    parser.add_argument(
        "--verify", action="store_true", help="Verify an existing export without writing"
    )
    args = parser.parse_args()
    try:
        tree = build_tree(hardware=args.hardware, bin_dir=args.bin_dir)
        operation = verify_tree if args.verify else export
        operation(args.destination, tree)
    except (KeyError, ValueError, OSError, ConfigError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(tree) - 1} payload files and SHA256SUMS in {args.destination}")


if __name__ == "__main__":
    main()
