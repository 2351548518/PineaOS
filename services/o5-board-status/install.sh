#!/bin/sh
# Run on the board, with Harness closed.
set -eu
cd "$(dirname "$0")"
unit=pineacam-board-status.service
app=/opt/pineacam/o5-board-status
if [ "$(id -u)" != 0 ] || [ "$(pwd -P)" != "$app" ]; then
    echo "Run as root from $app." >&2
    exit 1
fi
test -f /maixapp/modelbest/current/apps/map_omni_cam2/config.example.json
if pgrep -x o5-harness-rs >/dev/null; then
    echo "Exit Harness before installing." >&2
    exit 1
fi
if [ -e "/etc/systemd/system/$unit" ]; then
    grep -Fq "$app/board_status.py" "/etc/systemd/system/$unit" || exit 1
elif ss -H -lnt 'sport = :18765' | grep -q .; then
    echo "Port 18765 already in use." >&2
    exit 1
fi

install -m 0644 "$unit" "/etc/systemd/system/$unit"
systemctl daemon-reload
systemctl restart "$unit"
curl -fsS --noproxy '*' --retry 4 --retry-delay 1 --retry-connrefused --max-time 3 \
    -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:18765/board-status
echo
systemctl is-active "$unit"
python3 -B configure.py
systemctl enable "$unit"
systemctl is-enabled "$unit"
