#!/bin/sh
# Run in a trusted ARM64 stage. Probe binaries are never installed on the desktop.
set -eu
cd "$(dirname "$0")/.."
test "$(uname -m)" = aarch64
test -r build/ax/include/ax_ivps_api.h
umask 022
g++ -std=c++17 -O2 -Wall -Wextra native/settings_prepare.cpp -o native/settings_prepare -lcrypto
g++ -std=c++17 -O2 -Wall -Wextra -DPINEA_SENSOR native/settings_prepare.cpp -o native/camera_prepare -lcrypto
g++ -std=c++17 -O2 -shared -fPIC -Wl,-z,defs -Ibuild/ax/include native/settings_vo.cpp -o native/libsettings_vo.so
g++ -std=c++17 -O3 -shared -fPIC -Wl,-z,defs -Ibuild/ax/include native/camera_vo.cpp -o native/libcamera_vo.so -ldl
if [ "${1:-}" = "--with-probes" ]; then
    g++ -std=c++17 -O2 -DPINEA_SURFACE_TEST -Ibuild/ax/include native/settings_vo.cpp -o native/vo_smoke
    g++ -std=c++17 -O2 -DPINEA_TEST_FUNC native/settings_prepare.cpp -o native/settings_probe -lcrypto
    g++ -std=c++17 -O2 -DPINEA_TEST_FUNC -DPINEA_SENSOR native/settings_prepare.cpp -o native/camera_probe -lcrypto
fi
