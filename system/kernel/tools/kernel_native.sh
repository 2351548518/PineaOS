#!/bin/bash
# Isolated compilation experiment. Never installs, changes /boot or loads a module.
set -euo pipefail
test "$(id -u)" != 0
root="${PINEA_BUILD_ROOT:-/var/cache/pineabuild27}"
test -d "$root/work" && test "$root" != / && test "$root" != /boot
cd "$root/work"
prefix="$PWD/dep"
export BISON_PKGDATADIR="$prefix/usr/share/bison" M4="$prefix/usr/bin/m4"
export PATH="$prefix/usr/bin:/usr/bin:/bin"
export LD_LIBRARY_PATH="$prefix/usr/lib/aarch64-linux-gnu"
export LIBRARY_PATH="$LD_LIBRARY_PATH"
export HOSTCFLAGS="-O2 -I$prefix/usr/include"
export ARCH=arm64
export KBUILD_BUILD_USER=build KBUILD_BUILD_HOST=pinea
src="$PWD/linux-4.19.125"
export HOME="$PWD"
export TMPDIR="$PWD/tmp"
mkdir -p "$TMPDIR"
ulimit -v 220000
ulimit -c 0
test "$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)" -gt 190000
target="$1"
case "$target" in stock | pids | memory-pids | memory-pids-cpu) ;; *) exit 2 ;; esac
mode="$2"
out="$PWD/out-$target"
mkdir -p "$out"
cd "$out"
build() {
    if [ -r /sys/class/thermal/thermal_zone0/temp ]; then
        test "$(cat /sys/class/thermal/thermal_zone0/temp)" -lt 74000
    fi
    test "$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)" -gt 145000
    make -C "$src" -s -j1 O="$out" ARCH=arm64 HOSTCFLAGS="$HOSTCFLAGS" "$@"
}
if [ "$mode" = "config" ]; then
    if [ "$target" = stock ]; then
        cp "$root/stock.config" .config
    else
        "$src/scripts/kconfig/merge_config.sh" -m "$root/stock.config" "$root/$target.fragment"
    fi
    build olddefconfig
    base="$root/work/out-stock/.config"
    if [ "$target" = stock ]; then base="$root/stock.config"; fi
    python3 -IB "$root/kernel_effective.py" "$target" "$base" .config
elif [ "$mode" = "abi" ]; then
    build prepare
    mkdir -p layout
    cp "$root/kernel_layout.c" layout/
    echo 'obj-m += kernel27_layout.o' >layout/Makefile
    build M="$out/layout" kernel27_layout.s
    grep '^\s*\.ascii.*->PINEA_' layout/kernel27_layout.s
elif [ "$mode" = "objects" ]; then
    case "$target" in
        stock) build kernel/cgroup/cgroup.o ;;
        pids) build kernel/cgroup/pids.o ;;
        memory-pids) build mm/memcontrol.o ;;
        memory-pids-cpu) build kernel/cgroup/pids.o mm/memcontrol.o kernel/sched/core.o kernel/cgroup/cgroup.o arch/arm64/mm/init.o ;;
    esac
    find kernel mm arch/arm64/mm -name '*.o' -printf '%p %s\n' 2>/dev/null || :
else
    exit 2
fi
