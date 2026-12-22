#!/bin/bash
# A local, unprivileged target-side rebuild. Never writes a boot volume.
set -euo pipefail
test "$(uname -m)" = aarch64 && test "$(id -u)" != 0 || {
    echo 'Requires non-root ARM64 Linux'
    exit 2
}
umask 077
here="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$here"
python3 -IB tools/check_recovery.py
base="$here/build/kernel27"
dest="$(mktemp -d ./experiment-XXXXXXXX)"
export PINEA_BUILD_ROOT="$here/${dest#./}"
test "${PINEA_BUILD_ROOT// /}" = "$PINEA_BUILD_ROOT" || {
    echo 'Choose a directory with no spaces'
    exit 2
}
cd "$PINEA_BUILD_ROOT"
mkdir work
cp "$here/build/system27/firmware/kernel.config" stock.config
cp "$base"/*.fragment "$here"/tools/kernel27_{layout.c,effective.py,native.sh} .
for pkg in "$base"/hostdeps/*.deb; do dpkg-deb -x "$pkg" work/dep; done
archive=maix_ax620e_sdk_kernel-140716baac208402ec33bc51b1cf6493949d16d5
tar --no-same-owner --no-same-permissions --strip-components=2 -C work -xzf "$base/$archive.tar.gz" "$archive/linux/linux-4.19.125"
for config in stock pids memory-pids memory-pids-cpu; do
    nice -n 18 bash kernel_native.sh "$config" config | tee "$config-config.log"
    nice -n 18 bash kernel_native.sh "$config" abi | tee "$config-abi.log"
done
nice -n 18 bash kernel_native.sh memory-pids-cpu objects | tee objects.log
echo "Object build completed in $PINEA_BUILD_ROOT. No boot image was generated."
