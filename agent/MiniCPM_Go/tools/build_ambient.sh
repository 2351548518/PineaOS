#!/bin/sh
# Board build in a staged tree only. SDK include dir also holds pybind11 2.13.6.
set -eu
cd "$(dirname "$0")/.."
test "$(uname -m)" = "aarch64"
test "$(pwd -P)" != "/maixapp/apps/minicpm_go"
sdk="$(cd "${1:-../../msp}" && pwd -P)"
test -f "$sdk/maix_camera.hpp"
test -f "$sdk/pybind11/pybind11.h"
maix=/usr/local/lib/python3.13/site-packages/maix/_maix.so
echo "881dbf5b09e61b1f8457f4019884874e149cce0d784ecc31f88053d07c01b018  $maix" | sha256sum -c -
test "$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)" -ge 336000
out=$(mktemp -d ./app/.ambient-build-XXXXXX)
trap 'rm -f "$out/_ambient_isp.so" "$out/_ambient_frame.so"; rmdir "$out"' EXIT
# No use of OpenCV types in these headers. Suppress its large transitive includes.
# Bound compiler memory on the 1 GB board without changing scheduler or swap.
(
    ulimit -v 315392
    nice -n 15 g++ -std=c++17 -fPIC -fvisibility=hidden -DOPENCV_ALL_HPP -mcpu=cortex-a53 \
        -Os -g0 --param ggc-min-expand=8 --param ggc-min-heapsize=4096 -shared \
        $(python3-config --includes) -I"$sdk" -I/usr/include/opencv4 native/ambient_frame.cpp \
        -o "$out/_ambient_frame.so" "$maix" -L/opt/lib -lax_sys -Wl,-z,relro,-z,now -s
    nice -n 15 g++ -Wall -Werror -O3 -std=c++17 -fPIC -fvisibility=hidden -mcpu=cortex-a53 \
        -shared $(python3-config --includes) -I"$sdk" native/ambient_isp.cpp \
        -o "$out/_ambient_isp.so" -L/opt/lib -lax_proton -Wl,-z,relro,-z,now -s
)
chmod 644 "$out"/*.so
mv "$out/_ambient_frame.so" "$out/_ambient_isp.so" ./app/
sha256sum app/_ambient_frame.so app/_ambient_isp.so
