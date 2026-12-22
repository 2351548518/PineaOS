"""Offline recovery of one pinned MaixCAM2 kernel. No drive scan or write by default."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Standalone kits contain SHA256.json and their own fixed build/system27 tree.
KERNEL_ROOT = ROOT if (ROOT / "SHA256.json").is_file() else ROOT.parent / "kernel"
FW = KERNEL_ROOT / "build/system27/firmware"
MANIFEST = "91b9b8586c7e30dd3b5bbe77f4f9d734e4b551e021ee9b311b94fcc3bc5450d0"
KERNEL = "18125ec4f7a71df52920fe7373dd8d9779b6a9899b20465aa703a70877df6b20"
MARKERS = {
    "boot.bin": "a213586defc6c3a80f8cbddcb332d84d2ef9f140a2290d24c209cab6ad5f213d",
    "uboot.bin": "78ac10e824e7dbed32f299acab31b733069f4f5f6f40bb77abc356d99f8b45be",
    "atf.img": "2b010615206d967f036f05f76fa2aa4bf6f884e3dac9c46cbc39dd0f96013390",
    "dtb.img": "059449f5da64396763f42843bb517ac88f2c741517e28c3789455972986f7152",
}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def regular(path, directory=False):
    st = path.lstat()
    check(
        not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
        "reparse point refused",
    )
    if directory:
        check(stat.S_ISDIR(st.st_mode), "expected directory")
    else:
        check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "linked or special file refused")
        check(st.st_size <= 64 * 1024**2, "unexpected file size")
    return st.st_size


def digest(path):
    regular(path)
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_source():
    regular(FW, True)
    check(FW.resolve(strict=True) == FW, "linked firmware directory")
    manifest = FW / "SHA256SUMS"
    check(regular(manifest) < 8192, "manifest size")
    data = manifest.read_bytes()
    check(hashlib.sha256(data).hexdigest() == MANIFEST, "manifest mismatch")
    entries = {}
    for line in data.decode("ascii").splitlines():
        sha, name = line.split("  ", 1)
        check(
            name not in entries
            and all(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", p) for p in name.split("/")),
            "invalid manifest path",
        )
        path = FW / name
        for parent in path.parents:
            if parent == FW:
                break
            regular(parent, True)
        check(digest(path) == sha, "firmware file mismatch")
        entries[name] = sha
    check(len(entries) == 38 and entries.get("boot/kernel.img") == KERNEL, "kernel mismatch")
    check(all(entries.get("boot/" + k) == v for k, v in MARKERS.items()), "marker mismatch")
    return FW / "boot/kernel.img"


def parse_drive(value):
    check(re.fullmatch(r"[A-Za-z]:[\\/]?", value), "use a single drive letter with colon")
    return value[0].upper()


def validate_media(info):
    check(
        info["type"] == "Removable" and info["bus"] in ("USB", "SD", "MMC"),
        "removable card reader required",
    )
    check(
        info["fs"] in ("FAT", "FAT16", "FAT32") and info["first"] == 1 and info["second"] is True,
        "unexpected card layout",
    )
    check(info["safe"] is True and info["volume"] and info["size"] > 0, "unsafe disk")
    return info


def media(letter):
    check(os.name == "nt" and re.fullmatch("[A-Z]", letter), "drive access requires Windows")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    root = letter + ":\\"
    buf = ctypes.create_unicode_buffer(32768)
    check(
        0 < k.GetWindowsDirectoryW(buf, len(buf)) < len(buf) and buf.value[:2].upper() != root[:2],
        "system volume refused",
    )
    check(k.GetDriveTypeW(root) == 2, "fixed or non-local volume refused")
    check(
        k.QueryDosDeviceW(root[:2], buf, len(buf))
        and re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", buf.value),
        "virtual drive refused",
    )
    check(0 < k.GetSystemDirectoryW(buf, len(buf)) < len(buf), "missing Windows system directory")
    shell = Path(buf.value) / "WindowsPowerShell/v1.0/powershell.exe"
    # Only a validated A-Z character is inserted. No serials or user labels are printed.
    script = r"""
$ErrorActionPreference='Stop'
$letter='LETTER'
$p=Get-Partition -DriveLetter $letter
$v=Get-Volume -DriveLetter $letter
$d=Get-Disk -Number $p.DiskNumber
$other=Get-Partition -DiskNumber $p.DiskNumber -PartitionNumber 2
@{type=[string]$v.DriveType; bus=[string]$d.BusType; fs=[string]$v.FileSystem
  first=$p.PartitionNumber; second=($other.Size -gt 0); size=$p.Size; volume=$v.UniqueId
  disk=$p.DiskNumber; safe=($d.IsBoot -eq $false -and $d.IsSystem -eq $false -and
    $p.IsBoot -eq $false -and $p.IsSystem -eq $false -and $d.IsOffline -eq $false)
} | ConvertTo-Json -Compress
""".replace("LETTER", letter)
    result = subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
    )
    check(result.returncode == 0, "cannot verify disk identity")
    return Path(root), validate_media(json.loads(result.stdout))


def inspect(root):
    regular(root, True)
    for name, sha in MARKERS.items():
        check(digest(root / name) == sha, "wrong card or boot files changed")
    return digest(root / "kernel.img")


def copy_verified(src, dest, expected):
    regular(src)
    with src.open("rb") as inp, dest.open("xb") as out:
        shutil.copyfileobj(inp, out)
        out.flush()
        os.fsync(out.fileno())
    check(digest(dest) == expected, "copy verification failed")


def recover(letter, write):
    source = verify_source()
    print("Backup verified (38 files). kernel.img SHA256", KERNEL)
    if letter is None:
        check(not write, "restore requires --drive")
        return
    original = media(letter)
    root, _ = original
    current = inspect(root)
    if current == KERNEL:
        print("Kernel already matches. No changes.")
        return
    if not write:
        print("Card verified. Kernel differs. Read-only mode.")
        return
    target = root / "kernel.img"
    check(
        shutil.disk_usage(root).free >= regular(source) + regular(target) + 1024**2,
        "insufficient free space",
    )
    suffix = secrets.token_hex(8)
    backup = root / ("kernel-" + suffix + ".bak")
    pending = root / ("kernel-" + suffix + ".tmp")
    check(media(letter) == original and inspect(root) == current, "card changed before backup")
    copy_verified(target, backup, current)
    print("Previous kernel backed up as", backup.name, flush=True)
    copy_verified(source, pending, KERNEL)
    # Leave both copies in place on error. Never delete an unknown file after a card swap.
    check(
        media(letter) == original
        and inspect(root) == current
        and digest(backup) == current
        and digest(pending) == KERNEL,
        "card or copy changed before replacement",
    )
    os.replace(pending, target)
    check(media(letter) == original and inspect(root) == KERNEL, "readback failed, keep backup")
    print("Restored kernel verified. Keep the backup and eject safely.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", help="Windows removable SD boot volume, e.g. E:")
    parser.add_argument(
        "--restore-kernel", action="store_true", help="back up and replace kernel.img"
    )
    args = parser.parse_args()
    try:
        recover(parse_drive(args.drive) if args.drive is not None else None, args.restore_kernel)
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as exc:
        detail = str(exc) if type(exc) is ValueError else type(exc).__name__
        print("Recovery stopped.", detail, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
