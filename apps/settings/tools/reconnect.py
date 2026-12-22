"""Explicit offline-only failure test. No real target, no startup config writes."""

import time, sys, json, hashlib, secrets, os
from pathlib import Path

BASE = Path(__file__).resolve().parent
LIVE = Path("/opt/pineacam/apps16/settings").resolve()
sys.path[:0] = [str(LIVE), str(BASE.parent / "tools"), str(BASE.parent / "tests")]
import settings_wireless as net
import settings_adapter as driver
from verify_buddy import maintenance
from activate import idle
from device import state


def run():
    from maix import network, sys as sdk

    pins = json.loads((BASE / "pins41.json").read_bytes())["new"]
    for file, digest in pins.items():
        assert hashlib.sha256((LIVE / file).read_bytes()).hexdigest() == digest
    radio = network.wifi.Wifi()
    assert net._only_usb_sessions(sdk.ip_address()) and driver._remote_idle(wifi_save=True)
    guard, origin = net._context(radio, switch=True)
    before = net._profiles()
    assert (
        guard == "reconnect"
        and origin
        and Path("/sys/class/net/wlan0/carrier").read_text().strip() == "0"
    )
    assert driver._network(sdk.ip_address(), wlan=driver.WLAN)["wlan0"] == "未连接"
    token = idle()

    def ready():
        return (
            net._context(radio, switch=True) == ("reconnect", origin) and before == net._profiles()
        )

    def home():
        return state() == str(token[0]) + " home"

    print(
        "Offline, stale DHCP address present",
        bool(net._status().get("ip_address")),
        "STA guard",
        guard,
        "network page reports offline",
    )
    w = net.Wireless()
    try:
        assert w.request("scan") == ("wifi", "scan")
        stop = time.monotonic() + 8
        while time.monotonic() < stop:
            row = w.read()
            if row:
                break
            time.sleep(0.09)
        assert row and row[1].splitlines()[0] == "list reconnect"
        assert not any(" current-" in s for s in row[1].splitlines()[1:])
        options = [i for i, (_, kind, _) in enumerate(w.items) if kind == "psk"]
        print(
            "Real scan count",
            len(w.items),
            "selectable WPA2",
            len(options),
            "no false current label",
        )
        if options:
            assert w.request("select " + str(options[0])) == ("wifi", "edit")
            assert w.request("back")[1].startswith("list reconnect")
            print("PASS real list -> password -> list without credentials")
        assert w.request("exit") == ("wifi", "exit")
    finally:
        w.close()
    for cancel in (True, False):
        assert ready() and idle() == token
        w = net.Wireless()
        try:
            w.items = [("pd-test-" + secrets.token_hex(11), "psk", -100)]
            w.radio = radio
            w.origin = origin
            w.stage = "list"
            w.expiry = time.monotonic() + 90
            assert w.request("select 0") == ("wifi", "edit")
            for c in secrets.token_hex(13).encode():
                w.request("key " + str(c))
            assert w.request("continue") == ("wifi", "confirm")
            assert ready() and idle() == token and not w._save
            start = time.monotonic()
            assert w.request("confirm") == ("wifi", "connecting")
            p = net._profiles()
            assert w.profile in p and net._disabled(p[origin[0]][1])
            assert set(p) == set(before) | {w.profile}
            while True:
                if not home() or (cancel and time.monotonic() - start > 0.8):
                    result = w.request("exit")
                    break
                result = w.read()
                if result:
                    break
                time.sleep(0.12)
            print(
                "Attempt",
                "cancel" if cancel else "timeout",
                round(time.monotonic() - start, 2),
                "seconds",
                result[1],
            )
            assert result == ("wifi", "exit" if cancel else "result restoring_timeout")
        finally:
            w.close()
            end = time.monotonic() + 6
            while not ready() and time.monotonic() < end:
                time.sleep(0.2)
            print("Automatic recovery", ready(), "exact profile set", net._profiles() == before)
        assert ready() and home()
    print("PASS both attempts, old automatic retry restored and no startup write")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--offline-failure"]:
        raise SystemExit(2)
    with maintenance():
        run()
