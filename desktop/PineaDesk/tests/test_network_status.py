"""The status icons must distinguish association from the route to MAP."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import desktop_ui, quick_panel, pacing


def test_monitor_expiry_and_link():
    def observed(state, age=0, iface="wlan0", level=4):
        raw = f"state={state}\nupdated={1000 - age}\niface={iface}\n".encode()
        with (
            patch.object(pacing, "_sample", return_value=raw),
            patch.object(pacing.time, "time", return_value=1000),
            patch.object(pacing, "wifi_level", return_value=level),
        ):
            return pacing.HomeMeters().poll(1)[-1]

    for failed in ("no_ip", "no_route", "gateway", "dns", "tcp", "tls", "timeout", "service"):
        assert observed(failed) == -3
        assert observed(failed, level=0) == 0
        assert observed(failed, level=-1) == -3
        assert observed(failed, iface="eth0") == 4
        assert observed(failed, age=91) == 4
        assert observed(failed, age=-1) == 4
    for ok in ("checking", "online", "", "no_wifi"):
        assert observed(ok) == 4
    for raw in (b"", b"updated=invalid", b"updated=" + b"2" * 200):
        with patch.object(pacing, "_sample", return_value=raw):
            assert not pacing.map_alert()


def test_warning_paints_differently_from_no_wifi_and_good_wifi():
    for flag in (0, 4, -1, -2):
        assert (
            desktop_ui._link_tile(97, False, -3).tobytes()
            != desktop_ui._link_tile(97, False, flag).tobytes()
        )
        assert (
            quick_panel._status((97, False, -3)).tobytes()
            != quick_panel._status((97, False, flag)).tobytes()
        )
    assert quick_panel._link({"link_status": (97, False, -3)}) == (97, False, -3)
