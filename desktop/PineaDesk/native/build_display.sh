#!/bin/sh
# Run from a private staging directory on the paired board, never the live app.
set -eu
cd "$(dirname "$0")"
case "$(pwd -P)" in /maixapp/*)
    echo 'Use a staging directory' >&2
    exit 2
    ;;
esac
test "$(uname -m)" = aarch64
flags="-std=c++17 -mcpu=cortex-a53 -Wall -Werror -fPIC -fvisibility=hidden -I/usr/include/libdrm -O3"
build=$(mktemp -d .gfx24.XXXXXX)
trap 'rm -f "$build/libdisplay24.so" "$build/test24" "$build/test26" "$build/planes24"; rmdir "$build"' EXIT
g++ $flags -DSURFACE_TEST video_output.cpp window_surface.cpp -o "$build/test24"
"$build/test24"
g++ $flags -DWM26_TEST window_manager.cpp -o "$build/test26"
"$build/test26"
g++ $flags -shared video_output.cpp window_surface.cpp window_manager.cpp window_status.cpp -o "$build/libdisplay24.so" -Wl,-z,now,-z,relro -s
python3 -IBu ../tests/window_manager_flow.py "$build/libdisplay24.so"
gcc -Wall -Werror -O2 -I/usr/include/libdrm ../tools/planes.c -ldrm -o "$build/planes24"
chmod 644 "$build/libdisplay24.so"
mv "$build/planes24" planes24
mv "$build/libdisplay24.so" libdisplay24.so
sha256sum libdisplay24.so
