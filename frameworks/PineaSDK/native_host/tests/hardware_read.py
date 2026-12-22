"""Paired board only. Compare public settings values in memory; never print values.
No writes, scan, pairing, DHCP changes, media sessions or external connections.
"""

from pathlib import Path
import sys, time, statistics
from unittest.mock import patch

assert __debug__
base = Path(sys.argv[1]).resolve(strict=True)
sys.path[:0] = [str(base / "sdk"), str(base / "settings")]
import pinea_runtime as sdk
import settings_adapter as adapter

assert sdk.ROOT == base and sdk.native_host()


def sockets():
    return sum(p.is_socket() for p in Path("/proc/self/fd").iterdir())


def measure(fn):
    samples = []
    for _ in range(21):
        t = time.perf_counter_ns()
        out = fn()
        samples.append((time.perf_counter_ns() - t) / 1e6)
    return out, round(statistics.median(samples[1:]), 3)


def network_dict(response):
    pairs = dict(item.split("=", 1) for item in response[1].split("|"))
    # Different RSSI samples are expected between reads.
    return {k: v for k, v in pairs.items() if k != "signal"}


with sdk.Application("settings") as p:
    p._hardware = True
    assert p.window
    p.frame()
    count = sockets()
    now = time.perf_counter()
    p.event(1, 166, 122)
    p.poll()
    p.frame()
    opened = (time.perf_counter() - now) * 1000
    assert p.adapter is None and not p.errors and "maix" not in sys.modules
    assert sockets() == count + 1
    net, ms = measure(lambda: p._request("settings", "network"))
    assert net[0] == "network"
    for i in range(15):
        p.event(5, data=b"focus\n0")
        assert sockets() == count
        p.event(5, data=b"focus\n1")
        assert sockets() == count + 1
    p.event(4)
    assert sockets() == count
    p.event(1, 166, 122)
    assert sockets() == count + 1
    p.event(1, 320, 400)  # Open the prompt only, no sensor.
    assert sockets() == count and p.adapter is None
assert sockets() == count
native = adapter._native_prefs(adapter.CONFIG)
assert native is not None
keys = ("sound", "camera", "locale", "comm", "usb")
for key in keys:
    assert native.query(key) is not None, key
a = adapter.SettingsAdapter()
b = adapter.SettingsAdapter()
ours = {k: a._query(k) for k in keys}
assert "maix" not in sys.modules
with patch.object(adapter, "_native_prefs", return_value=None):
    prior = {k: b._query(k) for k in keys}
    legacy, old_ms = measure(lambda: b.request("settings", "network"))
for k in keys:
    if ours[k] != prior[k]:
        raise AssertionError("Preference differs: " + k)
assert network_dict(net) == network_dict(legacy), "Network status differs"
a.close()
b.close()
print("Read-only preference groups matched:", len(keys))
print("Network snapshot matched; 15 cover/resume cycles and prompt release passed")
print("First network frame ms", round(opened, 3), "query median ms old, new", old_ms, ms)
