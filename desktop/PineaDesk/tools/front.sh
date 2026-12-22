#!/bin/sh
# PineaDesk front v1. Only the interactive launcher entry is selected here.
# The original ELF stays next to its own dl_lib and can be invoked directly.
set -u
stock=/maixapp/apps/launcher/launcher.pineadesk-original
desk=/maixapp/apps/pinea_desk/main.py
state=/run/pineadesk
umask 077
if ! mkdir -p "$state" || [ ! -r "$desk" ] || [ ! -x /usr/local/bin/python3 ] ||
    [ -f "$state/stock" ] || [ -e "$state/inflight" ]; then
    exec "$stock" "$@"
fi
# A crash leaves the marker in place. The next invocation returns to stock.
if ! (
    set -C
    : >"$state/inflight"
) 2>/dev/null; then
    exec "$stock" "$@"
fi
umask 022
exec /usr/local/bin/python3 -I -B "$desk" --home
