#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/bb
umask 022
/bin/busybox mount -t devtmpfs dev /dev
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sys /sys
exec >/dev/ttyS0 2>&1 </dev/null
/bin/busybox --install -s /bb
shutdown_guest() {
    set +e
    sync
    echo "PINEA FINISH=$1"
    /bin/busybox poweroff -f
    sleep 20
}
trap 'shutdown_guest $?' EXIT
trap 'echo "PINEA stopped at line $LINENO"' ERR
for m in virtio virtio_ring virtio_pci_modern_dev virtio_pci_legacy_dev virtio_pci virtio_blk nls_iso8859-1; do
    if [ -f "/mod/$m.ko" ]; then /bin/busybox insmod "/mod/$m.ko"; fi
done
python3.10 -IB -c 'import hashlib, pathlib, os, json, stat, re, shutil, subprocess, struct; print("PINEA builder ready")'
rsync --version | head -n 1
if [ ! -f /installer.pyz ]; then
    for t in mkfs.fat fsck.fat mkfs.ext4 e2fsck; do command -v "$t"; done
    truncate -s 128M /tmp/fat
    mkfs.fat -F 32 -s 1 -n BOOT -h 2048 /tmp/fat
    fsck.fat -n /tmp/fat
    truncate -s 64M /tmp/ext
    mkfs.ext4 -q -m 2 -b 4096 -E lazy_itable_init=1,lazy_journal_init=1 /tmp/ext
    e2fsck -fn /tmp/ext
    python3.10 -IB /factory.py --self-test
    exit 0
fi
sleep 1
if [ "$(cat /sys/block/vda/ro)" = 0 ]; then
    echo "PINEA checking journal on disposable copy"
    e2fsck -pf /dev/vda2 || test "$?" -eq 1
fi
e2fsck -fn /dev/vda2
test "$(cat /sys/block/vdb/vdb1/size)" = 262145
test "$(cat /sys/block/vdb/vdb2/size)" = 21495808
test "$(cat /sys/block/vda/vda1/start)" = 2048
test "$(cat /sys/block/vda/vda2/start)" = 266240
/bin/busybox mount -t vfat -o ro,nodev,nosuid,noexec /dev/vda1 /fat
/bin/busybox mount -t ext4 -o ro,noload,nodev,nosuid,noexec /dev/vda2 /src
mkfs.fat -F 32 -s 1 -n BOOT -h 2048 /dev/vdb1
mkfs.ext4 -q -m 2 -b 4096 -L pinea-root -E lazy_itable_init=1,lazy_journal_init=1 /dev/vdb2
/bin/busybox mount -t vfat -o nodev,nosuid,noexec /dev/vdb1 /boot
/bin/busybox mount -t ext4 -o nodev,nosuid,noexec,noatime /dev/vdb2 /dst
python3.10 -IBu /factory.py
sync
for d in /dst /boot /src /fat; do /bin/busybox umount "$d"; done
fsck.fat -n /dev/vdb1
e2fsck -fn /dev/vdb2
echo "PINEA filesystems verified"
