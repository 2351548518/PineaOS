"""Synthetic APs, routing tables and control socket. No hardware or OS network writes."""

import contextlib
import io
import struct
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
sys.path.insert(0, str(ROOT / "app"))
import settings_wireless as wifi
import settings_adapter as driver


def ap(name=b"sample", flags="[WPA2-PSK-CCMP][ESS]", signal=-52):
    return NS(ssid=name, security=flags, rssi=signal)


class SimulatedControl:
    def __init__(self):
        self.commands = []
        self.marker = b""
        self.status = b"wpa_state=DISCONNECTED"
        self.other = b""
        self.sent_secret = False
        self.derived = False
        self.previous = b"office"
        self.original = b""

    def __call__(self, cmd):
        op = cmd.split(b" ")[0]
        self.commands.append(op)
        if b"test-only" in cmd:
            self.sent_secret = True
        if op == b"STATUS":
            return self.status
        if op == b"LIST_NETWORKS":
            extra = b"\n7\tsample\tany\t[DISABLED]" if self.marker else b""
            return b"network id / ssid / bssid / flags" + extra + self.other
        if op == b"ADD_NETWORK":
            return b"7"
        if cmd.startswith(b"SET_NETWORK 7 id_str "):
            self.marker = cmd.split(b" ")[-1]
        if cmd.startswith(b"SET_NETWORK 7 psk "):
            self.derived = len(cmd.split(b" ")[-1]) == 64
        if cmd == b"GET_NETWORK 7 id_str":
            return self.marker
        if cmd == b"GET_NETWORK 7 ssid":
            return b'"sample"'
        if cmd == b"GET_NETWORK 0 ssid":
            return b'"' + self.previous + b'"'
        if cmd == b"GET_NETWORK 0 id_str":
            raise OSError
        if cmd == b"SELECT_NETWORK 7":
            self.other = b"\n0\t" + self.previous + b"\tany\t[DISABLED]"
        if cmd == b"REMOVE_NETWORK 7":
            self.marker = b""
        if cmd == b"ENABLE_NETWORK 0":
            self.other = self.original
        if op not in (b"SET_NETWORK", b"ENABLE_NETWORK", b"REMOVE_NETWORK", b"SELECT_NETWORK"):
            raise AssertionError("unexpected operation")
        return b"OK"


class Tests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.control = SimulatedControl()
        self.radio = Mock()
        self.radio.is_ap_mode.return_value = False
        self.radio.start_scan.return_value = 0
        self.radio.get_scan_result.return_value = [ap()]
        self.ip = {}
        sdk = NS(
            network=NS(wifi=NS(Wifi=Mock(return_value=self.radio))),
            err=NS(Err=NS(ERR_NONE=0)),
            sys=NS(ip_address=lambda: self.ip),
        )
        stack.enter_context(patch.dict(sys.modules, {"maix": sdk}))
        stack.enter_context(patch.object(wifi, "_send", self.control))
        stack.enter_context(
            patch.object(wifi.socket, "socket", side_effect=AssertionError("no live sockets"))
        )
        self.check = stack.enter_context(
            patch.object(wifi, "_only_usb_sessions", return_value=True)
        )
        self.clock = stack.enter_context(patch.object(wifi.time, "monotonic", return_value=1.0))
        self.w = wifi.Wireless()
        self.addCleanup(self.w.close)

    def scan(self):
        self.assertEqual(self.w.request("scan"), ("wifi", "scan"))
        self.assertIsNone(self.w.read())
        self.clock.return_value += 2.5
        return self.w.read()[1]

    def prepare(self):
        self.assertIn("list ok", self.scan())
        self.assertEqual(self.w.request("select 0"), ("wifi", "edit"))
        for i, char in enumerate(b"test-only"):
            self.assertEqual(self.w.request(f"key {char}"), ("wifi", f"length {i + 1}"))
        self.assertEqual(self.w.request("continue"), ("wifi", "confirm"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_explicit_connection_only_no_persistence_or_console(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.prepare()
            self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
            self.assertEqual(len(self.w.secret), 0)
            self.assertTrue(self.control.derived)
            self.assertFalse(self.control.sent_secret)
            self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=192.0.2.9"
            self.clock.return_value += 1.0
            self.assertEqual(self.w.read(), ("wifi", "result ok"))
            self.w.close()
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn(b"REMOVE_NETWORK", self.control.commands)
        self.assertNotIn(b"SAVE_CONFIG", self.control.commands)
        self.radio.connect.assert_not_called()
        self.radio.disconnect.assert_not_called()

    def online(self):
        self.ip["wlan0"] = "192.0.2.15"
        self.control.status = b"wpa_state=COMPLETED\nmode=station\nid=0\nip_address=192.0.2.15"
        self.control.original = self.control.other = b"\n0\toffice\tany\t[CURRENT]"
        self.radio.get_scan_result.return_value = [ap(), ap(b"office", signal=-70)]

    def switch(self):
        self.online()
        self.assertIn("list online", self.scan())
        self.assertEqual(self.w.request("select 0"), ("wifi", "edit"))
        for c in b"test-only":
            self.w.request("key " + str(c))
        self.w.request("continue")
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
        self.assertIn(b"SELECT_NETWORK", self.control.commands)

    def test_online_can_reselect_and_cancel_without_disruption(self):
        self.online()
        self.assertEqual(
            self.scan().splitlines(),
            ["list online", "0 psk -52 sample", "1 current-psk -70 office"],
        )
        self.assertEqual(self.w.request("select 1"), ("wifi", "edit"))
        self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertFalse(set(self.control.commands) - {b"STATUS", b"GET_NETWORK", b"LIST_NETWORKS"})

    def test_online_success_requires_target_profile_and_new_lease_even_if_ip_repeated(self):
        self.switch()
        self.clock.return_value += 1
        self.assertIsNone(self.w.read())  # still attached to original
        self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=192.0.2.15"
        with patch.object(wifi, "_FreshAddress") as dhcp:
            lease = dhcp.return_value
            lease.ready.side_effect = [False, True]
            for n in range(2):
                self.clock.return_value += 1
                self.assertIsNone(self.w.read())
            self.clock.return_value += 1
            self.assertEqual(self.w.read(), ("wifi", "result ok"))
            dhcp.assert_called_once()
            lease.close.assert_called_once()
        self.assertNotIn(b"ENABLE_NETWORK", self.control.commands)
        self.assertNotIn(b"REMOVE_NETWORK", self.control.commands)

    def test_switch_timeout_recovers_original(self):
        self.switch()
        self.clock.return_value += 26
        self.assertEqual(self.w.read(), ("wifi", "result restoring_timeout"))
        self.assertLess(
            self.control.commands.index(b"REMOVE_NETWORK"),
            self.control.commands.index(b"ENABLE_NETWORK"),
        )
        self.assertEqual(self.control.other, self.control.original)
        self.w.close()
        self.assertEqual(self.control.commands.count(b"ENABLE_NETWORK"), 1)

    def test_cancel_after_association_restarts_dhcp_on_original(self):
        self.switch()
        self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=192.0.2.15"
        self.clock.return_value += 1
        with patch.object(wifi, "_FreshAddress"), patch.object(wifi, "_restart_dhcp") as restart:
            self.assertIsNone(self.w.read())
            self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
            restart.assert_called_once()
        self.assertEqual(self.control.other, self.control.original)

    def test_no_restore_of_a_reused_id(self):
        self.switch()
        self.control.other = b"\n0\tunrelated\tany\t[DISABLED]"
        self.assertEqual(self.w.request("exit"), ("wifi", "result recover"))
        self.assertNotIn(b"ENABLE_NETWORK", self.control.commands)

    def test_revalidate_at_confirmation(self):
        self.online()
        self.scan()
        self.w.request("select 0")
        for c in b"test-only":
            self.w.request("key " + str(c))
        self.w.request("continue")
        self.control.other = b"\n0\tchanged\tany\t[CURRENT]"
        self.assertEqual(self.w.request("confirm"), ("wifi", "result changed"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_psk_transition_networks(self):
        for flags in ("[WPA2-PSK+SAE-CCMP][ESS]", "[RSN-PSK-CCMP+TKIP][ESS]"):
            self.assertEqual(wifi._protocol(flags), "psk")
        for flags in ("[WPA2-SAE-CCMP]", "[RSN-EAP-CCMP]", "[RSN-PSK-TKIP]"):
            self.assertEqual(wifi._protocol(flags), "other")

    def test_address_events_must_match_wlan_and_ipv4(self):
        lease = wifi._FreshAddress.__new__(wifi._FreshAddress)
        lease.index = 6
        lease.address = None

        def packet(kind, index):
            return struct.pack(
                "=IHHIIBBBB IHH4s", 32, kind, 0, 0, 0, 2, 24, 0, 0, index, 8, 2, b"\xc0\x00\x02\x0f"
            )

        lease._consume(packet(20, 7))
        self.assertIsNone(lease.address)
        lease._consume(packet(20, 7) + packet(20, 6))
        self.assertEqual(lease.address, "192.0.2.15")
        lease._consume(packet(21, 6))
        self.assertIsNone(lease.address)

    def test_cancel_password_timeout_and_remove_pending(self):
        self.prepare()
        self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.assertFalse(self.w.secret)
        self.prepare()
        self.w.request("confirm")
        self.clock.return_value += 26
        self.assertEqual(self.w.read(), ("wifi", "result timeout"))
        self.assertIn(b"REMOVE_NETWORK", self.control.commands)

    def test_do_not_remove_profile_after_id_reuse(self):
        self.prepare()
        self.w.request("confirm")
        self.control.marker = b'"different"'
        self.assertEqual(self.w.request("exit"), ("wifi", "result cleanup"))
        self.assertNotIn(b"REMOVE_NETWORK", self.control.commands)

    def test_cancel_reports_unverified_removal(self):
        self.prepare()
        self.w.request("confirm")
        with patch.object(wifi, "_send", side_effect=TimeoutError()):
            self.assertEqual(self.w.request("exit"), ("wifi", "result cleanup"))
        self.assertFalse(self.w.secret or self.w.items)

    def test_guard_rechecked_before_activation(self):
        self.prepare()
        self.check.side_effect = [True, False]
        self.assertEqual(self.w.request("confirm"), ("wifi", "result ssh"))
        self.assertNotIn(b"ENABLE_NETWORK", self.control.commands)
        self.assertIn(b"REMOVE_NETWORK", self.control.commands)

    def test_multiple_active_or_uncertain_state_is_read_only(self):
        self.control.other = b"\n3\tother\tany\t\n4\textra\tany\t[TEMP-DISABLED]"
        self.assertTrue(self.scan().startswith("list multiple"))
        self.assertEqual(self.w.request("select 0"), ("wifi", "result multiple"))
        self.control.other = b""
        self.check.side_effect = OSError()
        self.assertTrue(self.scan().startswith("list unknown"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def disconnected(self):
        self.online()
        self.control.status = b"wpa_state=SCANNING\nip_address=192.0.2.15"
        self.control.original = self.control.other = b"\n0\toffice\tany\t"

    def test_auto_join_with_stale_ip_allows_switch_without_false_current(self):
        self.disconnected()
        for flags in (b"", b"[TEMP-DISABLED]", b"[CURRENT]", b"[CURRENT][TEMP-DISABLED]"):
            self.control.other = self.control.original + flags
            for state in ("INACTIVE", "DISCONNECTED", "SCANNING", "ASSOCIATING", "4WAY_HANDSHAKE"):
                self.control.status = ("wpa_state=" + state + "\nip_address=192.0.2.15").encode()
                self.assertEqual(
                    self.scan().splitlines(),
                    ["list reconnect", "0 psk -52 sample", "1 psk -70 office"],
                )
                self.assertEqual(self.w.request("select 0"), ("wifi", "edit"))
                self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertFalse(set(self.control.commands) - {b"STATUS", b"LIST_NETWORKS"})

    def test_background_refresh_in_place_and_hotspot_reappears(self):
        self.online()
        self.assertIn("current-psk", self.scan())
        self.disconnected()
        self.clock.return_value += 2.2
        self.assertEqual(
            self.w.read()[1].splitlines(),
            ["list reconnect", "0 psk -52 sample", "1 psk -70 office"],
        )
        self.clock.return_value += 2.2
        self.assertIsNone(self.w.read())
        self.online()
        self.clock.return_value += 2.2
        self.assertIn("current-psk", self.w.read()[1])
        self.radio.start_scan.assert_called_once()
        self.control.status = b"wpa_state=SCANNING\nid=3"
        self.assertEqual(self.w.request("select 0"), ("wifi", "result busy"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_auto_join_refresh_does_not_extend_idle_deadline(self):
        self.disconnected()
        self.scan()
        for _ in range(5):
            self.clock.return_value += 22
            self.assertIsNone(self.w.read())
        self.clock.return_value += 11
        self.assertEqual(self.w.read(), ("wifi", "result expired"))

    def test_manual_steps_restore_input_and_retire_it_on_list(self):
        self.disconnected()
        self.w._save = Mock()
        self.assertIn("list reconnect", self.scan())
        self.clock.return_value += 110
        self.assertEqual(self.w.request("select 0"), ("wifi", "edit"))
        for code in b"test-only":
            self.clock.return_value += 17
            self.assertTrue(self.w.request("key " + str(code))[1].startswith("length "))
        self.assertEqual(self.w.request("continue"), ("wifi", "confirm"))
        self.assertEqual(self.w.request("save"), ("wifi", "save"))
        self.assertEqual(self.w.request("back"), ("wifi", "confirm"))
        self.assertEqual(self.w.request("back"), ("wifi", "resume 9"))
        self.assertEqual(self.w.request("delete"), ("wifi", "length 8"))
        self.assertIn("list reconnect", self.w.request("back")[1])
        self.assertFalse(self.w.secret)
        self.assertIsNone(self.w.choice)
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.w._save.assert_not_called()

    def test_cancel_reenables_same_profile_including_composite_flags(self):
        for tag in (b"[DISABLED][TEMP-DISABLED]", b"[CURRENT][DISABLED]"):
            self.disconnected()
            self.scan()
            self.w.request("select 0")
            for c in b"test-only":
                self.w.request("key " + str(c))
            self.w.request("continue")
            self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
            self.control.other = self.control.original + tag
            self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
            self.assertEqual(self.control.other, self.control.original)
            self.control.marker = b""

    def test_external_disable_is_not_reported_as_success(self):
        self.switch()
        self.control.original = b"\n0\toffice\tany\t[DISABLED]"
        self.assertEqual(self.w.request("exit"), ("wifi", "result recover"))

    def test_offline_same_profile_can_transition_but_requires_a_new_lease(self):
        self.online()
        self.scan()
        self.w.request("select 0")
        self.disconnected()
        for c in b"test-only":
            self.w.request("key " + str(c))
        self.w.request("continue")
        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
        self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=192.0.2.15"
        with patch.object(wifi, "_FreshAddress") as dhcp, patch.object(wifi, "_restart_dhcp"):
            dhcp.return_value.ready.return_value = False
            for _ in range(2):
                self.clock.return_value += 1
                self.assertIsNone(self.w.read())
            self.clock.return_value += 25
            self.assertEqual(self.w.read(), ("wifi", "result restoring_dhcp"))
            dhcp.return_value.close.assert_called_once()

    def test_single_profile_unknown_flags_and_ap_are_protected(self):
        self.disconnected()
        self.control.other += b"[UNSUPPORTED]"
        self.assertIn("list busy", self.scan())
        self.radio.is_ap_mode.return_value = True
        self.assertEqual(self.w.request("scan"), ("wifi", "result ap"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_disabled_only_and_stale_ip_require_new_lease(self):
        self.control.status = b"wpa_state=SCANNING\nip_address=192.0.2.15"
        self.control.other = b"\n4\tsaved\tany\t[DISABLED][TEMP-DISABLED]"
        self.prepare()
        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
        self.assertTrue(self.w.needs_lease)
        self.assertNotIn(b"SELECT_NETWORK", self.control.commands)

    def test_hotspot_changes_during_entry_same_and_different_dhcp_address(self):
        # Each endpoint has the same saved profile, but can be associated,
        # scanning, in a retry backoff or in the middle of a new handshake.
        def link(state):
            self.disconnected()
            if state == "COMPLETED":
                self.online()
            if state == "TEMP":
                self.control.other += b"[TEMP-DISABLED]"
            if state == "4WAY_HANDSHAKE":
                self.control.status = b"wpa_state=4WAY_HANDSHAKE\nid=0\nip_address=192.0.2.15"
                self.control.other += b"[CURRENT]"

        states = ("COMPLETED", "SCANNING", "TEMP", "4WAY_HANDSHAKE")
        for start in states:
            for end in states:
                for ip in (b"192.0.2.15", b"198.51.100.10"):
                    with self.subTest(start=start, end=end, ip=ip):
                        self.control.marker = b""
                        self.control.commands.clear()
                        link(start)
                        self.scan()
                        self.assertEqual(self.w.request("select 0"), ("wifi", "edit"))
                        for c in b"test-only":
                            self.w.request("key " + str(c))
                        link(end)
                        self.w.request("continue")
                        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
                        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
                        self.assertEqual(self.control.commands.count(b"SELECT_NETWORK"), 1)
                        self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=" + ip
                        with patch.object(wifi, "_FreshAddress") as dhcp:
                            dhcp.return_value.ready.side_effect = [False, True]
                            for _ in range(2):
                                self.clock.return_value += 1
                                self.assertIsNone(self.w.read())
                            self.clock.return_value += 1
                            self.assertEqual(self.w.read(), ("wifi", "result ok"))
                            dhcp.return_value.ready.assert_called_with(ip.decode())
                            dhcp.return_value.close.assert_called_once()
                        self.assertFalse(self.w.secret)
                        self.assertNotIn(b"SAVE_CONFIG", self.control.commands)

    def test_reconnect_open_network_back_and_cancel(self):
        self.disconnected()
        self.radio.get_scan_result.return_value = [ap(b"Guest", "[ESS]")]
        self.assertEqual(self.scan(), "list reconnect\n0 open -52 Guest")
        self.assertEqual(self.w.request("select 0"), ("wifi", "confirm"))
        self.assertTrue(self.w.request("back")[1].startswith("list reconnect"))
        self.w.request("select 0")
        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
        self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertFalse(self.control.derived)
        self.assertEqual(self.control.original, self.control.other)

    def test_reconnect_qr_cannot_resume_manual_input(self):
        self.disconnected()
        camera = Mock()
        frame = camera.read.return_value.resize.return_value
        frame.to_bytes.return_value = bytes(320 * 240 * 3)
        frame.find_qrcodes.return_value = [NS(payload=lambda: "WIFI:T:WPA;S:sample;P:test-only;;")]
        sdk = sys.modules["maix"]
        sdk.camera = NS(Camera=Mock(return_value=camera))
        sdk.image = NS(Format=NS(FMT_RGB888=5))
        self.assertEqual(self.w.request("qr"), ("wifi", "qr"))
        self.clock.return_value += 3.0
        self.assertEqual(self.w.read(), ("wifi", "found psk sample"))
        self.assertIsNone(self.w.media("@wifi-edit/0", 16, 32))
        self.assertEqual(self.w.request("back"), ("wifi", "exit"))
        self.assertFalse(self.w.secret)
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_auth_backoff_after_failed_switch_rearms_original(self):
        self.switch()
        self.clock.return_value += 26
        profiles = wifi._profiles

        def temporary():
            items = profiles()
            if b"7" in items:
                items[b"7"] = (b"sample", b"[TEMP-DISABLED]")
            return items

        with patch.object(wifi, "_profiles", side_effect=temporary):
            self.assertEqual(self.w.read(), ("wifi", "result restoring_auth"))
        self.assertEqual(self.control.other, self.control.original)

    def test_unrelated_auto_join_during_password_entry_requires_new_choice(self):
        self.disconnected()
        self.scan()
        self.w.request("select 0")
        for c in b"test-only":
            self.w.request("key " + str(c))
        self.w.request("continue")
        self.control.status = b"wpa_state=COMPLETED\nid=6"
        self.control.other = b"\n6\tthird\tany\t[CURRENT]"
        self.assertEqual(self.w.request("confirm"), ("wifi", "result changed"))
        self.assertFalse(self.w.secret)
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_scan_filter_and_open_confirmation(self):
        self.radio.get_scan_result.return_value = [
            ap(b"outdoor", "[ESS]", -20),
            ap(b""),
            ap(b"\xff"),
            ap(b"a\nb"),
            ap(b"duplicate"),
            ap(b"duplicate", "[ESS]"),
            ap(b"office", "[WPA2-EAP-CCMP][ESS]"),
        ]
        self.assertEqual(
            self.scan().splitlines(),
            ["list ok", "0 open -20 outdoor", "1 other -52 duplicate", "2 other -52 office"],
        )
        self.assertEqual(self.w.request("select 0"), ("wifi", "confirm"))
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.assertEqual(self.w.request("confirm"), ("wifi", "connecting"))
        self.assertFalse(self.control.derived)
        self.w.request("exit")
        self.assertIn(b"REMOVE_NETWORK", self.control.commands)

    def test_credential_entry_expires(self):
        self.prepare()
        self.clock.return_value += 121
        self.assertEqual(self.w.read(), ("wifi", "result expired"))
        self.assertFalse(self.w.secret or self.w.items)
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_separate_consent_before_wifi_persistence(self):
        saved = []

        def persist(name, secret, connected):
            self.assertTrue(connected())
            self.assertEqual(name, "sample")
            self.assertEqual(len(secret), 9)
            saved.append(1)
            return "saved"

        self.w._save = persist
        self.prepare()
        self.assertEqual(self.w.request("save"), ("wifi", "save"))
        self.assertFalse(saved)
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.assertEqual(self.w.request("save_confirm"), ("wifi", "connecting"))
        self.assertFalse(saved)
        self.control.status = b"wpa_state=COMPLETED\nid=7\nip_address=192.0.2.9"
        self.clock.return_value += 1.0
        self.assertEqual(self.w.read(), ("wifi", "result saved"))
        self.assertEqual(saved, [1])
        self.assertFalse(self.w.secret)

    def test_online_immediate_rescan_retries_busy_driver_without_link_change(self):
        self.online()
        self.radio.start_scan.side_effect = [0, 1, RuntimeError(), 0]
        self.assertIn("list online", self.scan())
        self.assertEqual(self.w.request("scan"), ("wifi", "scan"))
        for delta in (0.1, 0.3, 0.4, 1.9):
            self.clock.return_value += delta
            self.assertIsNone(self.w.read())
        self.clock.return_value += 0.2
        self.assertIn("list online", self.w.read()[1])
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)

    def test_scan_busy_stops_on_exit_and_on_retry_deadline(self):
        self.radio.start_scan.return_value = 1
        self.w.request("scan")
        self.w.request("exit")
        self.clock.return_value += 0.5
        self.assertIsNone(self.w.read())
        self.radio.start_scan.assert_called_once()
        self.w.request("scan")
        self.clock.return_value += 4.1
        self.assertEqual(self.w.read(), ("wifi", "result scan"))

    def test_wifi_qr_preview_and_consent(self):
        self.online()
        camera = Mock()
        frame = camera.read.return_value.resize.return_value
        frame.to_bytes.return_value = bytes(320 * 240 * 3)
        frame.find_qrcodes.return_value = [NS(payload=lambda: "WIFI:T:WPA;S:sample;P:test-only;;")]
        sdk = sys.modules["maix"]
        sdk.camera = NS(Camera=Mock(return_value=camera))
        sdk.image = NS(Format=NS(FMT_RGB888=5))
        self.radio.start_scan.side_effect = [1, 0]
        self.assertEqual(self.w.request("qr"), ("wifi", "qr"))
        self.assertEqual(self.w.read(), ("wifi", "qr"))
        self.assertIsNotNone(self.w.media("@wifi", 320, 240))
        self.clock.return_value += 0.4
        self.assertEqual(self.w.read(), ("wifi", "qr"))
        self.clock.return_value += 3.0
        self.assertEqual(self.w.read(), ("wifi", "found psk sample"))
        self.assertIsNone(self.w.media("@wifi", 320, 240))
        camera.close.assert_called_once()
        self.assertNotIn(b"ADD_NETWORK", self.control.commands)
        self.assertEqual(self.w.request("exit"), ("wifi", "exit"))
        self.assertFalse(self.w.secret)

    def test_qr_escape_rules_and_unsupported_types(self):
        self.assertEqual(
            wifi._wifi_code(r"WIFI:S:Foo\;Bar;T:WPA;P:pass\:word;;")[:2], ("Foo;Bar", "psk")
        )
        for code in (
            "https://invalid.local/",
            "WIFI:S:name;T:WEP;;",
            "WIFI:S:a;S:b;T:nopass;;",
            "WIFI:T:WPA;S:h;P:short;;",
            "WIFI:S:h;T:nopass;H:true;;",
        ):
            self.assertIsNone(wifi._wifi_code(code))

    def test_separate_module_lifecycle_and_no_automatic_scan(self):
        d = driver.SettingsAdapter()
        self.assertIsNone(d.read())
        self.radio.start_scan.assert_not_called()
        self.assertEqual(d.request("wifi", "scan"), ("wifi", "scan"))
        self.assertIsNone(d.read())
        self.assertEqual(d.request("wifi", "exit"), ("wifi", "exit"))
        d.close()
        self.radio.start_scan.assert_called_once()

    def test_usb_and_wlan_routes(self):
        # Undo the synthetic guard just for parsing these temporary fixtures.
        with tempfile.TemporaryDirectory() as name:
            proc = Path(name)
            hdr = "sl local_address rem_address st\n"
            (proc / "tcp").write_text(hdr + "0: 010200C0:0016 FFFFFFFF:ABCD 01\n", "ascii")
            (proc / "tcp6").write_text(hdr, "ascii")
            (proc / "wireless").write_text("wlan0: 0000 45. -61. -256\n", "ascii")
            (proc / "route").write_text("wlan0 00000000 010200C0 0003 0\n", "ascii")
            self.assertTrue(check_original({"usb0": "192.0.2.1"}, proc))
            self.assertFalse(check_original({"eth0": "192.0.2.1"}, proc))
            data = driver._network({}, proc)
            self.assertEqual(data["signal"], "-61 dBm")
            self.assertEqual(data["gateway"], "192.0.2.1")
            self.assertEqual(wifi._local_address("0000000000000000FFFF0000010200C0"), "192.0.2.1")


check_original = wifi._only_usb_sessions
if __name__ == "__main__":
    unittest.main()
