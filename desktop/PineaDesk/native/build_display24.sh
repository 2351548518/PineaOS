#!/bin/sh
# Run from a private staging directory on the paired board, never the live app.
set -eu
cd "$(dirname "$0")"
case "$(pwd -P)" in /maixapp/*) echo 'Use a staging directory' >&2; exit 2;; esac
test "$(uname -m)" = aarch64
flags="-std=c++17 -mcpu=cortex-a53 -Wall -Werror -fPIC -fvisibility=hidden -I/usr/include/libdrm -O3"
build=$(mktemp -d .gfx24.XXXXXX)
trap 'rm -f "$build/libdisplay24.so" "$build/test24" "$build/test26" "$build/planes24"; rmdir "$build"' EXIT
g++ $flags -DSURFACE_TEST vo24.cpp window24.cpp -o "$build/test24"
"$build/test24"
g++ $flags -DWM26_TEST wm26.cpp -o "$build/test26"
"$build/test26"
g++ $flags -shared vo24.cpp window24.cpp wm26.cpp wm_status26.cpp -o "$build/libdisplay24.so" -Wl,-z,now,-z,relro -s
python3 -IBu ../tests/wm26_flow.py "$build/libdisplay24.so"
gcc -Wall -Werror -O2 -I/usr/include/libdrm ../tools/planes24.c -ldrm -o "$build/planes24"
chmod 644 "$build/libdisplay24.so"
mv "$build/planes24" planes24
mv "$build/libdisplay24.so" libdisplay24.so
sha256sum libdisplay24.so
