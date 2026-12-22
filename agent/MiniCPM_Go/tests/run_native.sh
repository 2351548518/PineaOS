#!/bin/sh
# Run from the MiniCPM_Go project on the board, outside a device test batch.
# Needs a C++17 compiler, libcjson, libcurl, libcrypto and libsqlite3.
set -eu
test -f native/agent/runtime/session.hpp
test -f tests/native_integration.cpp
umask 077
work=$(mktemp -d /tmp/mgo-qa68.XXXXXXXX)
chmod 711 "$work"
cleanup() {
    rm -f -- "$work/test"
    rmdir -- "$work"
}
trap cleanup EXIT
if [ "$#" -eq 0 ]; then
    set -- native_replay operands list_condition board_catalog environment discovery summary native_recovery predicate window_receipts receipts native_integration native_binding native_scratch program native_program window_handoff runtime_artifacts provenance evidence native_safety loop context_layers
fi
for item; do
    case "$item" in
        *[!a-z0-9_]* | '') exit 2 ;;
    esac
    src=native/agent/tests/$item.cpp
    if [ ! -f "$src" ]; then src=tests/$item.cpp; fi
    test -f "$src"
    printf 'test %s\n' "$item"
    nice -n 12 g++ -O0 -std=c++17 -I native/agent --param=ggc-min-expand=10 --param=ggc-min-heapsize=8192 \
        -fno-var-tracking "$src" -o "$work/test" -lcurl -lcrypto -lcjson -lsqlite3 -pthread
    chmod 755 "$work/test"
    if [ "$(id -u)" -eq 0 ]; then
        (cd /tmp && timeout 30 runuser -u nobody -- "$work/test")
    else
        (cd /tmp && timeout 30 "$work/test")
    fi
    unlink "$work/test"
done
