#!/bin/bash
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/bb
/bin/busybox mount -t devtmpfs dev /dev
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sys /sys
exec >/dev/ttyS0 2>&1 </dev/null
/bin/busybox --install -s /bb
shutdown_guest() {
    echo "K29 DONE=$1"
    sync
    /bin/busybox poweroff -f
    sleep 30
}
trap 'shutdown_guest $?' EXIT
set -e
echo "K29 boot"
for tool in gcc aarch64-linux-gnu-gcc ld make perl sed grep tar bison flex kmod; do
    "$tool" --version | head -2
done
for m in virtio virtio_ring virtio_pci_modern_dev virtio_pci_legacy_dev virtio_pci virtio_blk; do
    test ! -f "/vm/$m.ko" || /bin/busybox insmod "/vm/$m.ko" || :
done
sleep 1
ls -la /dev/vd* || :
test -b /dev/vda
if grep -q 'k29.test=1' /proc/cmdline; then
    echo "K29 smoke"
    echo 'int main(){return 0;}' >/tmp/test.c
    gcc /tmp/test.c -o /tmp/test
    /tmp/test
    aarch64-linux-gnu-gcc -c /tmp/test.c -o /tmp/test.o
    tar cf /dev/vda -C /tmp test.o
    exit 0
fi
export KBUILD_BUILD_TIMESTAMP='Sat Feb 01 00:00:00 UTC 2025'
export KBUILD_BUILD_HOST=pineadesk KBUILD_BUILD_USER=offline KBUILD_BUILD_VERSION=1
export HOME_PATH=/proj PROJECT=AX630C_emmc_arm64_k419_sipeed_maixcam2
export ARCH=arm64 LIBC=glibc CROSS_COMPILE=aarch64-linux-gnu- LC_ALL=C
mkdir -p /proj/kernel /proj/images /proj/work/linux/out /results
cp /stub.cpio /proj/images/initramfs_rootfs.cpio
cd /proj/kernel
echo "K29 extracting"
tar xzf /sdk.tar.gz --strip-components=1
rm /sdk.tar.gz
cd linux/linux-4.19.125
cp /probe.c kernel/pinea_layout.c
echo "K29 preparing"
for target in stock pids memory-pids memory-pids-cpu; do
    out="/proj/work/linux/out/$target"
    mkdir -p "$out"
    cp "/$target.config" "$out/.config"
    make -s -j8 O="$out" olddefconfig
    cp "$out/.config" /results/"$target.config"
    make -s -j8 O="$out" kernel/pinea_layout.s
    grep 'ascii.*PINEA_' "$out/kernel/pinea_layout.s" >/results/"$target.abi"
    echo "K29 ABI $target"
    cat /results/"$target.abi"
done
tar cf /dev/vda -C /results .
sync
target="$(cat /target)"
out="/proj/work/linux/out/$target"
echo "K29 compiling $target"
make -s -j8 O="$out" drivers/soc/axera/
echo "K29 AX drivers built"
while :; do
    sleep 20
    grep -m2 -E '(fatal error:|: error:|No rule to make target)' /results/build.log || :
    echo "K29 object count $(find "$out" -type f -name '*.o' | wc -l)"
done &
watcher=$!
if make -s -j8 O="$out" Image modules >/results/build.log 2>&1; then
    kill "$watcher" || :
    echo "K29 linked"
    cp "$out/arch/arm64/boot/Image" "$out/System.map" "$out/Module.symvers" "$out/modules.order" /results/
    cp /target /results/
    cd /results
    sha256sum Image System.map Module.symvers modules.order *.config *.abi target >SHA256SUMS
    cat SHA256SUMS
    tar cf /dev/vda .
else
    kill "$watcher" || :
    tail -80 /results/build.log
    tar cf /dev/vda -C /results .
    exit 1
fi
