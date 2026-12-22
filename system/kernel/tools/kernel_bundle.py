"""Assemble local, non-bootable evidence and optional offline build inputs. Never transfer data."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_check import BASE, BUILD, PROFILES, report
from kernel_inputs import msp, pinmux, packages, qemu
from kernel_vm import CONFIGS, PREFIX, PREV, PROJECT

SOURCE_INPUTS = (
    "tools/kernel_inputs.py",
    "tools/kernel_guest.sh",
    "tools/kernel_vm.py",
    "tools/kernel_check.py",
    "tools/kernel_abi.py",
    "tools/kernel_bundle.py",
    "tools/kernel_effective.py",
    "tools/kernel_layout.c",
    "tests/test_kernel.py",
    "docs/cross_compilation.md",
)


def inputs():
    paths = [
        PREV / (PREFIX + ".tar.gz"),
        PREV / "pyelftools-0.32-py3-none-any.whl",
        BASE / "InRelease",
        BASE / "main.xz",
        qemu(offline=True),
        *msp(),
        *pinmux(),
        *packages(),
    ]
    paths.extend(path for path, _ in CONFIGS.values())
    paths.extend(BUILD / "system27/kbuild" / (profile + "-abi.log") for profile in PROFILES)
    paths.extend(sorted((BUILD / "system27/firmware/soc/ko").glob("*.ko")))
    return paths


def digest(path):
    if path.resolve() != path or not path.is_file() or not path.is_relative_to(PROJECT):
        raise ValueError(path)
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(files):
    return "".join(
        digest(path) + "  " + path.relative_to(PROJECT).as_posix() + "\n" for path in sorted(files)
    ).encode()


def verify_zip(path):
    with zipfile.ZipFile(path, "r") as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate entry")
        expected = {}
        for line in z.read("SHA256SUMS").decode().splitlines():
            sha, name = line.split("  ", 1)
            if name in expected or ".." in name.split("/") or "\\" in name or name.startswith("/"):
                raise ValueError(name)
            expected[name] = sha
        if set(names) != set(expected) | {"SHA256SUMS"}:
            raise ValueError("Incomplete archive")
        for name, sha in expected.items():
            with z.open(name) as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                    raise ValueError("Corrupt file " + name)


def package(profile, full):
    details = report(profile)
    if (
        not details["symbol_check"]["resolution_pass"]
        or details["flash_approved"]
        or json.loads((BASE / (profile + ".json")).read_text()) != details
    ):
        raise ValueError("Review the build evidence and rerun kernel_check.py first")
    paths = inputs()
    files = [PROJECT / p for p in SOURCE_INPUTS]
    files.extend(BASE / (profile + "." + ext) for ext in ("raw", "log", "json"))
    if full:
        files.extend(paths)
    output = BASE / (
        "kernel29-" + profile + ("-offline" if full else "-evidence") + "-NO-FLASH.zip"
    )
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        archive = Path(tmp) / "pack.zip"
        fingerprint = manifest(paths)
        checksums = (
            manifest(files)
            + hashlib.sha256(fingerprint).hexdigest().encode()
            + b"  INPUTS.sha256\n"
        )
        with zipfile.ZipFile(archive, "x") as z:
            for path in sorted(files):
                name = path.relative_to(PROJECT).as_posix()
                mode = (
                    zipfile.ZIP_STORED
                    if path.suffix in (".nsis", ".deb", ".gz", ".xz", ".whl")
                    else zipfile.ZIP_DEFLATED
                )
                z.writestr(
                    zipfile.ZipInfo(name), path.read_bytes(), compress_type=mode, compresslevel=2
                )
            z.writestr(zipfile.ZipInfo("INPUTS.sha256"), fingerprint)
            z.writestr(zipfile.ZipInfo("SHA256SUMS"), checksums)
        verify_zip(archive)
        archive.replace(output)
    print(output, output.stat().st_size, digest(output))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile", choices=PROFILES)
    p.add_argument(
        "--full",
        action="store_true",
        help="Include pinned guest packages, SDK, QEMU setup and local driver backups",
    )
    args = p.parse_args()
    package(args.profile, args.full)
