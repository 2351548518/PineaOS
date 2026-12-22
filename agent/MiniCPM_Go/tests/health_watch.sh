#!/bin/sh
# Sleep without keeping a Python interpreter resident for the day.
set -eu
cd "$(dirname "$0")"
while :; do
    delay=$(/usr/bin/python3 -I -B health_watch.py --tick "$@")
    if [ "$delay" = 0 ]; then exit 0; fi
    /bin/sleep "$delay"
done
