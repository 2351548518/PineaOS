"""Exercise installed Rust UI without taking over the display. No Wi-Fi writes."""

from pathlib import Path
import sys, time, os, json, hashlib

BASE = Path(__file__).resolve().parent
LIVE = Path("/opt/pineacam/apps16").resolve()
sys.path[:0] = [
    str(BASE.parent / "tools"),
    str(BASE.parent / "tests"),
    str(LIVE / "sdk"),
    str(LIVE / "settings"),
    "/maixapp/apps/pinea_desk",
]
from verify_buddy import maintenance
from activate import idle
import settings_wireless as net
from pinea_runtime import Application


def test():
    for name, digest in json.loads((BASE / "pins37.json").read_bytes())["new"].items():
        assert hashlib.sha256((LIVE / "settings" / name).read_bytes()).hexdigest() == digest
    profile = net._profiles()
    initial = net._status()
    assert initial.get("wpa_state") == "COMPLETED"

    def unchanged():
        sta = net._status()
        assert sta.get("wpa_state") == "COMPLETED" and sta.get("id") == initial.get("id")
        assert sta.get("ip_address") == initial.get("ip_address") and net._profiles() == profile

    def paint():
        assert len(app.frame()) == 640 * 480 * 3 and app.errors == 0 and not app.result

    with Application("settings") as app:
        commands = []
        dispatch = app._request

        def allow(key, value):
            assert (key == "settings" and value == "network") or (
                key == "wifi" and (value in ("scan", "qr", "exit") or value.startswith("select "))
            )
            commands.append(key)
            result = dispatch(key, value)
            if key == "wifi" and result:
                print(
                    "Stage",
                    value.split(" ")[0],
                    result[1] if result[1].startswith("result ") else result[1].split(" ")[0],
                )
            return result

        app._request = allow
        paint()
        app.event(1, 320, 120)
        assert commands == ["settings"]
        paint()
        app.event(1, 100, 402)
        w = app.adapter._wifi
        assert w and w.stage == "scan"
        paint()
        until = time.monotonic() + 5
        while time.monotonic() < until:
            result = app.poll()
            if result:
                break
            time.sleep(0.04)
        assert w.stage == "list" and result[1].startswith("list online\n")
        rows = result[1].splitlines()[1:]
        paint()
        print(
            "Real scan online, count",
            len(rows),
            "current labels",
            sum(" current-" in s for s in rows),
        )
        supported = sorted(
            (i for i, (_, kind, rssi) in enumerate(w.items[:4]) if kind in ("psk", "open")),
            key=lambda i: " current-" in rows[i],
        )
        assert supported
        app.event(1, 153, 152 + 66 * supported[0])
        assert w.stage in ("edit", "confirm")
        paint()
        print("Real row entered", w.stage, "alternate", " current-" not in rows[supported[0]])
        app.back()
        paint()
        assert not w.stage
        unchanged()
        # Trigger a second scan immediately after cancelling selection.
        app.event(1, 100, 402)
        assert w.stage == "scan"
        retry = w.scan_retry is not None
        end = time.monotonic() + 7
        while time.monotonic() < end:
            result = app.poll()
            if result:
                break
            time.sleep(0.035)
        assert result and result[1].startswith("list online") and w.stage == "list"
        paint()
        app.back()
        print("Real immediate rescan ok, retry needed", retry)
        unchanged()
        for i in range(2):
            app.event(1, 320, 402)
            assert not w.stage and not w._cam
            paint()
            if i == 0:
                app.back()
                paint()
                continue
            app.event(1, 468, 401)
            assert w.stage == "qr" and w._cam is not None
            # Stop before the QR decoding delay. No camera frame is retained.
            limit = time.monotonic() + 1.5
            while time.monotonic() < limit and time.monotonic() < w._wait - 0.12:
                app.poll()
                if w._preview:
                    paint()
                    break
                time.sleep(0.03)
            assert app.media_count > 0
            app.back()
            assert w._cam is None and w._preview is None and not w.stage
            paint()
            print("QR permission re-opened, local preview drawn and closed")
        unchanged()
    print("PASS settings, network, list, selection, QR, cancellation; profile and IPv4 unchanged")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle-local-preview"]:
        raise SystemExit(2)
    with maintenance():
        idle()
        test()
