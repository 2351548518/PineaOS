"""Make a new PineaCAM SD image from an offline local source file. Never open a disk for writing."""

import argparse
import hashlib
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUPPORT = HERE / "support"
sys.path.insert(0, str(SUPPORT if SUPPORT.is_dir() else HERE.parents[1] / "system/kernel/tools"))
import kernel_inputs as host
from kernel_vm import Cpio, data_tar

MIB = 1024 * 1024
SECTOR = 512
BOOT_LBA = 2048
BOOT_SIZE = 262145
ROOT_LBA = 266240
ROOT_SIZE = 21495808
IMAGE_SIZE = (ROOT_LBA + ROOT_SIZE) * SECTOR
MBR_CODE = "0d0087a55200f3b6b52f32bcb39c0a267c014c4f50e90fcb95ea0039373c9d59"
PACKAGE = "PineaOS-0.3.0-pineacam-arm64.pyz"
PKG_SHA = "53df13dd2bc0b7925bfd2d89bc9454fabc49e0b0fc5de671cea219da86cf4bf3"
DEBS = """linux-image-5.15.0-25-generic linux-modules-5.15.0-25-generic busybox-static bash libtinfo6 libreadline8 libc6 libgcc-s1 libcrypt1 libpcre3 zlib1g libzstd1 libpcre2-8-0 liblzma5 libacl1 libselinux1 libattr1 coreutils grep sed mawk findutils kmod libkmod2 libcap2 libssl3 dosfstools libblkid1 libcom-err2 libext2fs2 libss2 libuuid1 e2fsprogs rsync libxxhash0 liblz4-1 libpopt0 python3.10-minimal libpython3.10-minimal libpython3.10-stdlib libffi8 libgcrypt20 libgpg-error0 libexpat1 libbz2-1.0 libbsd0 libmd0 libncursesw6 libmpdec3 libtirpc3 libnsl2 libsqlite3-0 libgssapi-krb5-2 libkrb5-3 libkeyutils1 libkrb5support0 libk5crypto3""".split()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def regular(path):
    if os.name == "nt":
        require(
            path.absolute().drive.endswith(":") and not path.absolute().drive.startswith("\\"),
            "use a local file on a drive letter",
        )
    st = path.lstat()
    require(
        stat.S_ISREG(st.st_mode) and path.resolve() == path.absolute(),
        "expected a regular file, no links",
    )
    return st.st_size


def layout(source, *, replay=False):
    size = regular(source)
    with source.open("rb") as f:
        header = f.read(MIB)
        f.seek(ROOT_LBA * SECTOR + 1024)
        sb = f.read(1024)
    require(len(header) == MIB and header[510:512] == b"\x55\xaa", "missing SD MBR")
    require(hashlib.sha256(header[:440]).hexdigest() == MBR_CODE, "unrecognised boot code")
    require(
        not any(header[478:510]) and not any(header[512:]),
        "unexpected partition or hidden boot area",
    )
    require(header[450] == 12 and header[466] == 131, "expected FAT32 and Linux partitions")
    require(
        struct.unpack_from("<II", header, 454) == (BOOT_LBA, BOOT_SIZE), "unexpected boot geometry"
    )
    lba, count = struct.unpack_from("<II", header, 470)
    require(
        lba == ROOT_LBA
        and count >= ROOT_SIZE
        and size % SECTOR == 0
        and (lba + count) * SECTOR <= size,
        "invalid SD root extent",
    )
    require(
        len(sb) == 1024 and sb[56:58] == b"\x53\xef" and sb[58:60] == b"\x01\x00",
        "ext4 needs a clean shutdown",
    )
    require(replay or not struct.unpack_from("<I", sb, 96)[0] & 4, "journal recovery needed")
    # Preserve only known boot code. Use fresh disk and volume IDs and an empty gap.
    mbr = bytearray(SECTOR)
    mbr[:440] = header[:440]
    mbr[440:444] = os.urandom(4)
    mbr[446:478] = bytes.fromhex("000401040c068106000800000100040000000140830390bf0010040000004801")
    struct.pack_into("<I", mbr, 474, ROOT_SIZE)
    mbr[510:] = b"\x55\xaa"
    return mbr


def public_key(path):
    import base64

    require(0 < regular(path) < 1024, "expected a small OpenSSH public key")
    parts = path.read_bytes().strip().split()
    require(
        len(parts) >= 2 and parts[0] == b"ssh-ed25519",
        "provide an Ed25519 public key, never a private key",
    )
    b = base64.b64decode(parts[1], validate=True)
    require(
        len(b) == 51 and b[:19] == b"\0\0\0\x0bssh-ed25519\0\0\0\x20", "invalid Ed25519 public key"
    )
    return b"ssh-ed25519 " + parts[1] + b"\n"


def prepare(cache, fetch, sevenzip):
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    host.BASE = cache.resolve()
    host.PACKAGES = DEBS
    deps = host.packages(offline=not fetch)
    if os.name == "nt":
        exe = host.prepare_qemu(not fetch, sevenzip)
    else:
        exe = shutil.which("qemu-system-x86_64")
        require(exe, "install qemu-system-x86 before building")
    return Path(exe), deps


def ramdisk(tmp, inputs, pkg, key=None):
    with (tmp / "guest.cpio").open("xb") as stream:
        fs = Cpio(stream)
        for d in "bb dev proc sys tmp bin sbin usr/bin usr/sbin etc mod src dst fat boot".split():
            fs.add(d, mode=0o40755)
        fs.add("dev/console", mode=0o20600, dev=(5, 1))
        fs.add("etc/passwd", b"root:x:0:0:root:/:/bin/sh\n")
        fs.add("etc/group", b"root:x:0:\n")
        for p in inputs:
            with data_tar(p) as tar:
                for entry in tar:
                    n = entry.name.removeprefix("./")
                    if n.startswith("boot/vmlinuz-"):
                        (tmp / "vmlinuz").write_bytes(tar.extractfile(entry).read())
                        continue
                    if p.name.startswith("linux-modules"):
                        if not re.search(
                            r"/(virtio(_ring|_pci|_pci_(modern|legacy)_dev|_blk)?|nls_iso8859-1)\.ko$",
                            n,
                        ):
                            continue
                        n = "mod/" + n.split("/")[-1]
                    if n.startswith(("boot/", "usr/share/")):
                        continue
                    if entry.isfile() or entry.islnk():
                        fs.add(n, tar.extractfile(entry).read(), stat.S_IFREG | entry.mode & 0o777)
                    elif entry.issym():
                        fs.add(n, entry.linkname.encode(), 0o120777)
        fs.add("bin/sh", b"bash", 0o120777)
        for f in (
            "guest.sh",
            "factory.py",
            "first_boot.py",
            "grow_root.py",
            "pinea-grow-root.service",
            "inventory.json",
        ):
            fs.add(
                "init" if f == "guest.sh" else f,
                (HERE / f).read_bytes().replace(b"\r\n", b"\n"),
                0o100755,
            )
        if pkg:
            require(regular(pkg) == 100088314, "unexpected installer length")
            b = pkg.read_bytes()
            require(
                hashlib.sha256(b).hexdigest() == PKG_SHA,
                "expected the official PineaOS v0.3.0 installer",
            )
            fs.add("installer.pyz", b)
        if key:
            fs.add("public.key", public_key(key))
        fs.end()


def run_vm(tmp, exe, disks, accel):
    cmd = [
        str(exe),
        "-no-user-config",
        "-display",
        "none",
        "-monitor",
        "none",
        "-vga",
        "none",
        "-nic",
        "none",
        "-serial",
        "stdio",
        "-no-reboot",
        "-accel",
        accel,
        "-smp",
        "2",
        "-m",
        "2048",
        "-kernel",
        "vmlinuz",
        "-initrd",
        "guest.cpio",
        "-append",
        "console=ttyS0 loglevel=3 panic=1",
    ]
    if os.name == "nt":
        cmd += ["-L", str(exe.parent / "share")]
    for i, disk in enumerate(disks):
        path = str(disk.resolve()).replace(",", ",,")
        cmd += [
            "-drive",
            "file="
            + path
            + ",format=raw,if=virtio"
            + (",readonly=on" if i == 0 and disk != tmp / "journal.raw" else ""),
        ]
    log = tmp / "build.log"
    with log.open("xb") as out:
        p = subprocess.run(
            cmd,
            cwd=tmp,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
    text = log.read_text(encoding="utf8", errors="replace")
    for line in text.splitlines():
        if line.startswith("PINEA "):
            print(line, flush=True)
    if p.returncode != 0 or "PINEA FINISH=0" not in text.splitlines():
        raise RuntimeError("SD builder VM failed:\n" + text[-1450:])


def build_disks(tmp, source, mbr, replay):
    path = tmp / "release.img"
    with path.open("xb") as f:
        f.write(mbr)
        f.truncate(IMAGE_SIZE)
    if replay:
        # The Linux VM only ever gets write access to this disposable copy.
        work = tmp / "journal.raw"
        with source.open("rb") as src, work.open("xb") as dst:
            shutil.copyfileobj(src, dst, 4 * MIB)
        require(regular(work) == regular(source), "short journal copy")
        source = work
    return [source, path]


def assemble(tmp, output, mbr):
    raw = tmp / "release.img"
    require(regular(raw) == IMAGE_SIZE, "unexpected output size")
    layout(raw)
    with raw.open("rb") as fp:
        require(fp.read(SECTOR) == mbr, "output partition validation failed")
        fp.seek(0)
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    # A concurrent process must not be able to substitute an existing output.
    os.link(raw, output)
    with output.with_suffix(".img.sha256").open("x", encoding="utf-8", newline="\n") as f:
        f.write(f"{digest}  {output.name}\n")
    print(output, digest, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument(
        "--replay-copy",
        action="store_true",
        help="check and replay the journal on a disposable copy of a shut-down source",
    )
    parser.add_argument("--package", type=Path, default=Path(PACKAGE))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ssh-public-key", type=Path)
    parser.add_argument("--cache", type=Path, default=HERE / "build" / "cache")
    parser.add_argument("--sevenzip", type=Path)
    parser.add_argument("--fetch", action="store_true", help="download pinned build tools only")
    parser.add_argument(
        "--self-test", action="store_true", help="test toolchain without reading a source image"
    )
    parser.add_argument(
        "--accel",
        choices=["whpx", "whpx,kernel-irqchip=off", "tcg,thread=multi", "kvm"],
        default="tcg,thread=multi",
    )
    args = parser.parse_args()
    if args.self_test:
        require(
            not args.source and not args.out and not args.ssh_public_key,
            "self-test takes no images or keys",
        )
        parent = args.cache
    else:
        require(args.source and args.out, "specify --source and --out")
        source = args.source.absolute()
        output = args.out.absolute()
        require(
            output.suffix == ".img"
            and not os.path.lexists(output)
            and not os.path.lexists(str(output) + ".sha256"),
            "choose a new .img output",
        )
        parent = output.parent
        require(
            parent.resolve() == parent
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,119}\.img", output.name),
            "use a plain output name",
        )
        require(
            shutil.disk_usage(parent).free
            > IMAGE_SIZE + MIB * 1024 + (regular(source) if args.replay_copy else 0),
            "not enough free space for output and private work copy",
        )
        mbr = layout(source, replay=args.replay_copy)
    exe, deps = prepare(args.cache, args.fetch, args.sevenzip)
    with tempfile.TemporaryDirectory(prefix="pinea-sd-", dir=parent) as scratch:
        tmp = Path(scratch)
        ramdisk(tmp, deps, None if args.self_test else args.package, args.ssh_public_key)
        if args.self_test:
            run_vm(tmp, exe, [], args.accel)
            return
        print(
            "Offline VM: using disposable copy."
            if args.replay_copy
            else "Offline VM: source attached read-only.",
            flush=True,
        )
        disks = build_disks(tmp, source, mbr, args.replay_copy)
        run_vm(tmp, exe, disks, args.accel)
        assemble(tmp, output, mbr)


if __name__ == "__main__":
    main()
