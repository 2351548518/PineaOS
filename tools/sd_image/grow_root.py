"""One-shot, grow-only operation for the fixed PineaCAM SD Kit layout."""

import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys

CARD = Path("/dev/mmcblk1")
ROOT = Path("/dev/mmcblk1p2")
BOOT = Path("/boot")
SYS = Path("/sys/class/block/mmcblk1")
STATE = Path("/var/lib/pinea-sd")
RESIZE = Path("/usr/sbin/resize2fs")
PARTX = Path("/usr/bin/partx")
SECTOR = 512
BLOCK = 4096
START = 266240
INITIAL = 21495808
LENGTH = 474  # MBR entry 2, offset 12
BOOT_CODE = "0d0087a55200f3b6b52f32bcb39c0a267c014c4f50e90fcb95ea0039373c9d59"
ENTRIES = bytes.fromhex("000401040c068106000800000100040000000140830390bf0010040000004801")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def number(path):
    return int(path.read_text(encoding="ascii").strip())


def plan(header, sectors):
    """Accept the exact kit MBR or the single possible result of growing it."""
    require(len(header) == 1048576 and header[510:512] == b"\x55\xaa", "invalid MBR")
    require(hashlib.sha256(header[:440]).hexdigest() == BOOT_CODE, "unknown boot code")
    require(not any(header[478:510]) and not any(header[512:]), "extra partition or boot data")
    require(
        header[444:LENGTH] == b"\0\0" + ENTRIES[:28],
        "unexpected partition type or location",
    )
    require(START + INITIAL <= sectors <= 2**32, "unsupported SD capacity")
    target = (sectors - START) // (BLOCK // SECTOR) * (BLOCK // SECTOR)
    current = struct.unpack_from("<I", header, LENGTH)[0]
    require(current in (INITIAL, target), "unexpected root length")
    mbr = header[:SECTOR]
    updated = mbr[:LENGTH] + struct.pack("<I", target) + mbr[LENGTH + 4 :]
    return current, target, updated


def ext4(sb, partition):
    require(len(sb) == 1024 and sb[56:58] == b"\x53\xef", "missing ext4")
    require(sb[58:60] == b"\x01\0" and not any(sb[404:408]), "filesystem needs attention")
    require(struct.unpack_from("<I", sb, 24)[0] == 2, "unexpected block size")
    compat, incompat = struct.unpack_from("<II", sb, 92)
    require(compat & 0x04 and compat & 0x10 and incompat & 0x40, "unsupported ext4 features")
    blocks = struct.unpack_from("<I", sb, 4)[0]
    if incompat & 0x80:
        blocks |= struct.unpack_from("<I", sb, 336)[0] << 32
    require(INITIAL * SECTOR <= blocks * BLOCK <= partition * SECTOR, "invalid ext4 size")
    return blocks, sb[104:120].hex()


def check_mounts():
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, right = line.split(" - ", 1)
        fields = left.split()
        mounts[fields[4]] = (fields[3], fields[5].split(","), right.split()[0])
    for mount, device, kind in (("/", ROOT, "ext4"), ("/boot", Path("/dev/mmcblk1p1"), "vfat")):
        src, flags, fs = mounts[mount]
        node = device.stat()
        require(
            stat.S_ISBLK(node.st_mode)
            and os.stat(mount).st_dev == node.st_rdev
            and src == "/"
            and "rw" in flags
            and fs == kind,
            "unexpected mount",
        )
    require(not (BOOT / "check_resize2fs").exists(), "other resize pending")


def card_size():
    check_mounts()
    require((SYS / "device/type").read_text().strip() == "SD", "not an SD card")
    require(
        number(SYS / "ro") == 0 and number(SYS / "queue/logical_block_size") == SECTOR,
        "unsupported sector or read-only card",
    )
    parts = {p.name for p in SYS.glob("mmcblk1p*")}
    require(parts == {"mmcblk1p1", "mmcblk1p2"}, "unexpected SD partitions")
    for node in (CARD, ROOT, Path("/dev/mmcblk1p1")):
        info = node.stat()
        require(
            stat.S_ISBLK(info.st_mode)
            and (SYS.parent / node.name / "dev").read_text().strip()
            == f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}",
            "mismatched device",
        )
    require(
        number(SYS / "mmcblk1p1/start") == 2048
        and number(SYS / "mmcblk1p1/size") == 262145
        and number(SYS / "mmcblk1p2/start") == START,
        "kernel partition mismatch",
    )
    require(number(Path("/sys/fs/ext4/mmcblk1p2/errors_count")) == 0, "ext4 errors")
    return number(SYS / "size")


def kernel_size():
    return number(SYS / "mmcblk1p2/size")


def read_fs(size):
    with ROOT.open("rb", buffering=0) as f:
        return ext4(os.pread(f.fileno(), 1024, 1024), size)


def durable(path, data):
    tmp = path.with_suffix(path.suffix + ".new")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def remember(mbr, sectors, uuid, current):
    # Bind a retry to the same filesystem, disk signature and card capacity.
    original = mbr[:LENGTH] + struct.pack("<I", INITIAL) + mbr[LENGTH + 4 :]
    before = STATE / "mbr.before"
    record = STATE / "grow.plan"
    data = json.dumps([hashlib.sha256(original).hexdigest(), sectors, uuid]).encode()
    if not record.exists():
        require(current == INITIAL, "no matching growth plan")
        if not before.exists():
            durable(before, original)
        require(before.read_bytes() == original, "backup belongs to another disk")
        durable(record, data)
    require(before.read_bytes() == original and record.read_bytes() == data, "growth plan mismatch")


def extend_table(mbr, updated):
    # Never delete/recreate partitions. Only the second length field may differ.
    require(
        len(mbr) == len(updated) == SECTOR
        and updated[:LENGTH] == mbr[:LENGTH]
        and updated[LENGTH + 4 :] == mbr[LENGTH + 4 :]
        and struct.unpack_from("<I", mbr, LENGTH)[0] == INITIAL
        and struct.unpack_from("<I", updated, LENGTH)[0] > INITIAL,
        "unsafe MBR change",
    )
    fd = os.open(CARD, os.O_RDWR | os.O_SYNC | os.O_NOFOLLOW)
    try:
        require(os.pread(fd, SECTOR, 0) == mbr, "MBR changed")
        require(os.pwrite(fd, updated, 0) == SECTOR, "short MBR write")
        os.fsync(fd)
        require(os.pread(fd, SECTOR, 0) == updated, "MBR readback failed")
    finally:
        os.close(fd)


def refresh(target):
    if kernel_size() != target:
        # Some kernels can only discover the larger partition at the next boot.
        try:
            subprocess.run([PARTX, "--update", "--nr", "2", CARD], timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    require(kernel_size() == target, "partition update pending; reboot normally to resume")


def grow(apply):
    sectors = card_size()
    with CARD.open("rb", buffering=0) as f:
        header = f.read(1048576)
        current, target, updated = plan(header, sectors)
        tail = os.pread(f.fileno(), SECTOR, (sectors - 1) * SECTOR)
        require(len(tail) == SECTOR, "short SD read")
        require(not tail.startswith(b"EFI PART"), "backup GPT detected")
    visible = kernel_size()
    require(
        visible == current or (visible == INITIAL and current == target), "kernel size mismatch"
    )
    blocks, uuid = read_fs(visible)
    goal = target * SECTOR // BLOCK
    print(
        f"PineaOS SD: root sectors {current} -> {target}, ext4 blocks {blocks} -> {goal}",
        flush=True,
    )
    require(
        all(p.is_file() and os.access(p, os.X_OK) for p in (PARTX, RESIZE)),
        "missing resize utilities",
    )
    if not apply:
        return
    remember(header[:SECTOR], sectors, uuid, current)
    if current != target:
        require(card_size() == sectors and kernel_size() == current, "card changed")
        extend_table(header[:SECTOR], updated)
    refresh(target)
    require(card_size() == sectors, "SD changed")
    with CARD.open("rb", buffering=0) as f:
        require(f.read(SECTOR) == updated, "partition verification failed")
    if blocks < goal:
        subprocess.run([RESIZE, ROOT], check=True)
        os.sync()
    require(read_fs(target) == (goal, uuid), "ext4 did not reach the target")
    require(kernel_size() == target and card_size() == sectors, "final geometry mismatch")
    result = f"Root: {target} sectors\next4: {goal} blocks of {BLOCK} bytes\n".encode()
    durable(BOOT / "GROW.OK", result)
    (BOOT / "GROW.ERR").unlink(missing_ok=True)
    durable(STATE / "grow.done", result)
    print("PineaOS SD: growth verified", flush=True)


def main():
    import fcntl

    require(os.getuid() == 0 and sys.flags.isolated, "run as root in isolated mode")
    require(sys.argv[1:] in (["--check"], ["--apply"]), "use --check or --apply")
    if sys.argv[1:] == ["--check"]:
        grow(False)
        return
    os.umask(0o077)
    check_mounts()
    STATE.mkdir(mode=0o700, exist_ok=True)
    require(
        STATE.resolve() == STATE and STATE.stat().st_uid == 0 and not STATE.stat().st_mode & 0o022,
        "unsafe state directory",
    )
    with (STATE / "grow.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (STATE / "grow.done").exists():
            return
        try:
            grow(True)
        except Exception:
            durable(
                BOOT / "GROW.ERR", b"Growth not verified. Check journalctl -u pinea-grow-root.\n"
            )
            raise


if __name__ == "__main__":
    main()
