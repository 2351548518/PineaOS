"""Synthetic station status, including stale DHCP data after a hotspot disappears."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import settings_adapter as driver


class StationStatus(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.wlan = self.base / "wlan0"
        self.wlan.mkdir()
        self.ip = {
            "wlan0": "192.0.2.8",
            "eth0": "192.0.2.9",
            "rndis0": "192.0.2.10",
            "ncm0": "192.0.2.11",
        }
        (self.base / "wireless").write_text("wlan0: 0000 55. -57. -256\n", "ascii")
        (self.base / "route").write_text("wlan0 00000000 010200C0 0003 0\n", "ascii")

    def sample(self):
        return driver._network(self.ip, self.base, wlan=self.wlan)

    def test_loss_masks_only_station_fields(self):
        (self.wlan / "carrier").write_bytes(b"0\n")
        (self.wlan / "operstate").write_bytes(b"up\n")
        self.assertEqual(
            self.sample(),
            dict(wlan0="未连接", eth0="192.0.2.9", usb0="192.0.2.10", usb1="192.0.2.11"),
        )
        self.assertEqual(self.ip["wlan0"], "192.0.2.8")
        (self.wlan / "carrier").write_bytes(b"1\n")
        self.assertEqual(self.sample()["wlan0"], "192.0.2.8")
        self.assertEqual(self.sample()["signal"], "-57 dBm")
        self.assertEqual(self.sample()["gateway"], "192.0.2.1")

    def test_operstate_down_even_when_carrier_unreadable(self):
        (self.wlan / "operstate").write_bytes(b"down\n")
        self.assertEqual(self.sample()["wlan0"], "未连接")
        (self.wlan / "carrier").write_bytes(b"1\n")
        info = self.sample()
        self.assertEqual(info["wlan0"], "未连接")
        self.assertNotIn("signal", info)
        self.assertNotIn("gateway", info)

    def test_ambiguous_or_missing_state_preserves_prior_readings(self):
        expected = driver._network(self.ip, self.base)
        self.assertEqual(self.sample(), expected)
        (self.wlan / "carrier").write_bytes(b"0?\n")
        (self.wlan / "operstate").write_bytes(b"unknown\n")
        self.assertEqual(self.sample(), expected)

    def test_network_page_station_and_ap_mode(self):
        adapter = driver.SettingsAdapter()
        (self.wlan / "carrier").write_bytes(b"0\n")
        sdk = SimpleNamespace(sys=SimpleNamespace(ip_address=lambda: self.ip))
        network = driver._network
        with (
            patch.dict(sys.modules, {"maix": sdk}),
            patch.object(driver, "BOOT", self.base),
            patch.object(driver, "WLAN", self.wlan),
            patch.object(driver, "_network", lambda ip, wlan=None: network(ip, self.base, wlan)),
        ):
            key, text = adapter.request("settings", "network")
            self.assertEqual(key, "settings")
            self.assertIn("wlan0=未连接", text)
            self.assertNotIn("signal=", text)
            self.assertNotIn("gateway=", text)
            (self.base / "wifi.ap").touch()
            self.assertIn("wlan0=192.0.2.8", adapter.request("settings", "network")[1])


if __name__ == "__main__":
    unittest.main()
