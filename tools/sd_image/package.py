"""Create a reproducible, source-only release with an explicit file allowlist."""

import argparse
import hashlib
from pathlib import Path
import zipfile

HERE = Path(__file__).resolve().parent
KERNEL = HERE.parents[1] / "system/kernel/tools"
NAME = "PineaOS-SD-Kit-0.3.0-2"
KIT_FILES = (
    "README.md",
    "make_image.py",
    "factory.py",
    "inventory.json",
    "first_boot.py",
    "grow_root.py",
    "pinea-grow-root.service",
    "guest.sh",
)
SUPPORT_FILES = ("kernel_inputs.py", "kernel_vm.py")


def sources():
    for name in KIT_FILES:
        yield name, HERE / name
    for name in SUPPORT_FILES:
        yield "support/" + name, KERNEL / name


def package(folder):
    folder.mkdir(exist_ok=True, parents=True)
    out = folder / (NAME + ".zip")
    checksum = out.with_suffix(".zip.sha256")
    if out.exists() or checksum.exists():
        raise FileExistsError("use a fresh destination")
    payload = {}
    for name, path in sources():
        if (
            path.resolve() != path
            or not path.is_file()
            or not 0 < path.stat().st_size <= 256 * 1024
        ):
            raise ValueError(name)
        data = path.read_text(encoding="utf-8")
        if "\0" in data:
            raise ValueError("unexpected non-text input")
        payload[name] = data.encode("utf-8")
    with zipfile.ZipFile(out, "x") as z:
        for name, data in sorted(payload.items()):
            info = zipfile.ZipInfo(NAME + "/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    with checksum.open("x", encoding="ascii", newline="\n") as f:
        f.write(f"{digest}  {out.name}\n")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, required=True)
    print(package(parser.parse_args().dest))
