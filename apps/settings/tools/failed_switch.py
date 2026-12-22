"""Run once with USB SSH, an idle desktop and explicit disruption consent."""

import hashlib, os, sys, secrets, time, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "new"), str(ROOT.parent / "tools"), str(ROOT.parent / "tests")]
import settings_wireless as net
import settings_adapter as driver
from verify_buddy import maintenance
from activate import idle


def main():
    from maix import network, sys as sdk

    pins = json.loads((ROOT / "pins37.json").read_bytes())["new"]
    assert (
        hashlib.sha256(Path(net.__file__).read_bytes()).hexdigest() == pins["settings_wireless.py"]
    )
    assert net._only_usb_sessions(sdk.ip_address())
    radio = network.wifi.Wifi()
    assert driver._remote_idle(wifi_save=True)
    w = net.Wireless()
    before = net._profiles()
    state, prev = net._context(radio, switch=True)
    assert state == "online" and prev
    old, ssid = prev

    def back():
        return (
            net._context(radio, switch=True) == ("online", prev)
            and net._profiles() == before
            and bool(net._status().get("ip_address"))
        )

    def wait(sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if back():
                return True
            time.sleep(0.25)
        return back()

    assert back()
    print("Precheck: stable station, USB management, Wi-Fi save route allowed")
    token = idle()
    try:
        name = "pd-qa-" + secrets.token_hex(11)
        w.radio = radio
        w.origin = prev
        w.items = [(name, "psk", -95)]
        w.stage = "list"
        w.expiry = time.monotonic() + 60.0
        assert w.request("select 0") == ("wifi", "edit")
        for c in secrets.token_hex(14).encode():
            w.request("key " + str(c))
        assert w.request("continue") == ("wifi", "confirm")
        assert back() and idle() == token
        start = time.monotonic()
        result = w.request("confirm")
        print("Temporary attempt", result[1])
        assert result == ("wifi", "connecting")
        profiles = net._profiles()
        print(
            "Target selected",
            w.profile in profiles,
            "previous disabled",
            profiles[old][1] == b"[DISABLED]",
        )
        away = False
        while True:
            if net._status().get("wpa_state") != "COMPLETED":
                away = True
            r = w.read()
            if r:
                break
            time.sleep(0.20)
        print(
            "Timed attempt",
            round(time.monotonic() - start, 2),
            "link handoff",
            away,
            "result",
            r[1],
        )
        assert r == ("wifi", "result restoring")
    finally:
        w.close()
        automatic = wait(12)
        print("Automatic recovery", automatic, "profiles restored", before == net._profiles())
        if not automatic:
            p = net._profiles()
            if (
                set(p) == set(before)
                and p.get(old, (None,))[0] == ssid
                and all(i == old or flags == b"[DISABLED]" for i, (_, flags) in p.items())
            ):
                assert net._send(b"SELECT_NETWORK " + old) == b"OK"
                print("Fallback restoration", wait(15))
        assert automatic
    assert back()
    print("PASS original station with IPv4, original profile set, no save")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--temporary-failure"]:
        raise SystemExit(2)
    with maintenance():
        main()
