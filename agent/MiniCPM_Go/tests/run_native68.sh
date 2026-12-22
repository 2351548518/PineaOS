#!/bin/sh
# Run from the MiniCPM_Go project on the board, outside a device test batch.
# Needs a C++17 compiler, libcjson, libcurl, libcrypto and libsqlite3.
set -eu
test -f native/agent/runtime/session.hpp
test -f tests/native_integration68.cpp
umask 077
work=$(mktemp -d /tmp/mgo-qa68.XXXXXXXX)
chmod 711 "$work"
cleanup() {
    rm -f -- "$work/test"
    rmdir -- "$work"
}
trap cleanup EXIT
if [ "$#" -eq 0 ]; then
    set -- native_replay70 operands70 list_condition70 board_catalog environment70 discovery70 summary70 native_recovery52 predicate68 windows68 receipts68 native_integration68 native_binding66 native_scratch65 program66 native_program53 windows65 runtime64 provenance64 evidence63 native_safety51 loop context_layers
fi
for item do
    case "$item" in
        *[!a-z0-9_]*|'') exit 2 ;;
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
