"""Exercise the scanner's display session without camera or serial hardware."""

import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import agent_bridge as ipc
import client
import main
import screen_operator
import session


class ScannerUart(unittest.TestCase):
    def setUp(self):
        self.listener = Mock()
        self.enterContext(patch.dict(sys.modules, {"maix": SimpleNamespace(comm=self.listener)}))
        self.enterContext(patch.object(session.select, "select", return_value=([1], [], [])))
        self.host = main.Host.__new__(main.Host)
        self.host.ending = self.host.error = False
        self.host.queued = self.host.current = None
        self.host.touch = SimpleNamespace(read=lambda: (0, 0, False))
        self.host.ui = SimpleNamespace(settings=False)
        self.item = {"id": "scan_qrcode"}

    def connect(self):
        bridge = session.Session("scan_qrcode")
        bridge.sock = Mock()
        bridge.ready = True
        bridge.request_uart = self.host.release_scanner_uart
        self.host.current = bridge
        return bridge

    def request(self, bridge, op=b"UART?"):
        bridge.sock.recv.return_value = op
        self.assertTrue(bridge.step(None, self.host.touch))
        return bridge.sock.sendall.call_args.args[0]

    def test_repeated_local_home_acknowledged_after_other_app_rebound(self):
        self.host.uart_rebound = True
        self.host._hosted = Mock()
        self.host.choose = lambda name: self.host.hosted({"id": name})
        self.enterContext(patch.object(ipc, "_current", return_value=1))
        self.enterContext(patch.object(ipc, "_watermark", 0))
        self.enterContext(patch.object(ipc, "_consumed", None))
        self.enterContext(patch.object(ipc, "release"))
        for key in "abc":
            packet = dict(
                owner=key * 16,
                tag=key * 16,
                start=time.monotonic(),
                app="scan_qrcode",
                op="open",
                rev=0,
                node="",
            )
            live = screen_operator.Live(packet.copy(), 1)
            packet.update(op="home", tag="f" * 16, rev=1)
            with (
                patch.object(ipc, "_read", return_value=json.dumps(packet).encode()),
                patch.object(screen_operator, "reply") as reply,
            ):
                live.advance(self.host)
                reply.assert_called_once_with(packet, "done", "home")
            self.assertFalse(self.host.ending)
        self.assertEqual(self.host._hosted.call_count, 3)
        self.assertEqual(self.listener.mock_calls, [])

    def test_only_real_port_open_transfers_listener_once_per_child(self):
        def scan(item):
            bridge = self.connect()
            comm = SimpleNamespace(CommProtocol=Mock())
            real = comm.CommProtocol
            client._scanner_uart(comm, lambda op: self.request(bridge, op), True)
            self.assertFalse(bridge.uart_granted)
            for _ in range(3):
                self.assertIs(comm.CommProtocol(), real.return_value)
                self.assertTrue(bridge.uart_granted)
            self.host.current = None

        self.host._hosted = scan
        self.host.hosted(self.item)
        self.assertFalse(self.host.ending)
        self.assertFalse(self.host.uart_released)
        self.listener.rm_default_comm_listener.assert_called_once()
        self.host.hosted(self.item)
        self.assertTrue(self.host.ending)
        self.assertEqual(self.listener.rm_default_comm_listener.call_count, 2)
        self.listener.add_default_comm_listener.assert_called_once()

    def test_legacy_entry_requests_before_start(self):
        exchange = Mock(return_value=b"K")
        client._scanner_uart(SimpleNamespace(), exchange, False)
        exchange.assert_called_once_with(b"UART?")

    def test_missing_or_expired_owner_cannot_transmit(self):
        for reason in (
            "detached",
            "finished",
            "stopping",
            "back_pending",
            "inactive",
            "no_handler",
        ):
            bridge = self.connect()
            if reason == "inactive":
                self.host.current = None
            elif reason == "no_handler":
                bridge.request_uart = None
            else:
                setattr(bridge, reason, time.monotonic())
            constructor = Mock()
            comm = SimpleNamespace(CommProtocol=constructor)
            client._scanner_uart(comm, lambda op: self.request(bridge, op), True)
            with self.assertRaises(client.ReturnToDesk):
                comm.CommProtocol()
            constructor.assert_not_called()
        self.listener.rm_default_comm_listener.assert_not_called()

    def test_other_clients_and_pre_handshake_requests_rejected(self):
        bridge = self.connect()
        bridge.ready = False
        with self.assertRaises(ValueError):
            self.request(bridge)
        bridge.ready = True
        bridge.app_id = "camera"
        with self.assertRaises(ValueError):
            self.request(bridge)
        self.listener.rm_default_comm_listener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
