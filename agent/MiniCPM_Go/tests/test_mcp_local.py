"""Offline conformance probes. Only uses the pinned sample plugins.
On the board: runuser -u minicpm-go -- python3 -IB - < tests/test_mcp_local.py
On PC: python -IB tests/test_mcp_local.py
"""

import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

BOARD = platform.machine().lower() in {"aarch64", "arm64"} and platform.system() == "Linux"
SOCKET = "/run/minicpm-mcp.sock"
NODE = shutil.which("node")
VERSION = "2025-11-25"
HELLO = {
    "protocolVersion": VERSION,
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1.0"},
}


def packet(method, params=None, number=None):
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    if number is not None:
        msg["id"] = number
    return (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def call(name, args, number):
    return packet("tools/call", {"name": name, "arguments": args}, number)


INIT = packet("initialize", HELLO, 1) + packet("notifications/initialized")
LIST = packet("tools/list", {}, 2)
DURATION = call("duration", {"milliseconds": 3723000}, "duration-id")
MEASURE = call("measure", {"text": "12#16#20"}, 4)


def deployment():
    project = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "mcp_stage", project / "native/agent/mcp/setup.py"
    )
    stage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stage)
    return stage


@unittest.skipIf(BOARD, "Deployment checks use a temporary PC tree")
class Release(unittest.TestCase):
    def test_package_checks_and_path_boundaries(self):
        stage = deployment()
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            packages = tmp / "examples"
            packages.mkdir()
            (packages / "measure.node.json").write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                stage.stage(
                    tmp / "release", stage.PROJECT / "app/addons/node/node_bundle.zip", packages
                )
            for name in ("../../out", ".secret", "d/../x", "d//file", "d\\outside", "/absolute"):
                with self.assertRaises(ValueError):
                    stage.put(tmp, name, b"bad")

    def test_rotation_and_failed_upgrade(self):
        stage = deployment()
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stage.ROOT = tmp / "mcp51"
            stage.BACKUP = tmp / "mcp51.previous"

            def create(name, n):
                path = tmp / name
                path.mkdir()
                (path / "version").write_text(n)
                return path

            def version(path):
                return (path / "version").read_text()

            def simulate_swap(left, right):
                left.rename(tmp / "old")
                right.rename(left)
                (tmp / "old").rename(right)

            create("mcp51", "v1")
            with (
                patch.object(stage, "owned_release"),
                patch.object(stage, "exchange", simulate_swap),
            ):
                stage.rotate(create("next", "v2"))
                self.assertEqual((version(stage.ROOT), version(stage.BACKUP)), ("v2", "v1"))
                rollback = create("retry", "v3")
                with patch.object(
                    stage, "exchange", side_effect=OSError("simulated unsupported exchange")
                ):
                    with self.assertRaises(OSError):
                        stage.rotate(rollback)
                self.assertEqual((version(stage.ROOT), version(stage.BACKUP)), ("v2", "v1"))
                self.assertEqual(version(rollback), "v3")
                stage.rotate()
                self.assertEqual((version(stage.ROOT), version(stage.BACKUP)), ("v1", "v2"))

    def test_regular_sync_preserves_local_policy(self):
        stage = deployment()
        with tempfile.TemporaryDirectory() as d:
            stage.ROOT = Path(d)
            stage.UNITS = Path(d)
            for unit, body in stage.FILES.items():
                (stage.UNITS / unit).write_bytes(body.encode())
            (stage.ROOT / "registry.json").write_text('{"enabled":false}')
            with (
                patch.object(stage, "owned_release"),
                patch.object(stage, "trusted", lambda p: p),
                patch.object(stage, "install") as install,
                patch.object(stage, "system") as system,
                patch.object(stage.sys, "argv", ["setup.py", "--sync"]),
                patch.object(stage.os, "geteuid", return_value=0, create=True),
            ):
                stage.main()
                self.assertFalse(install.called or system.called)


@unittest.skipUnless(
    (not BOARD and NODE) or (BOARD and Path(SOCKET).exists()),
    "Requires the local Node runtime or board MCP socket",
)
class Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if BOARD:
            import pwd

            if pwd.getpwuid(os.geteuid()).pw_name != "minicpm-go":
                raise unittest.SkipTest("run as minicpm-go on ARM")
            return
        stage = deployment()
        project = stage.PROJECT
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        stage.stage(cls.work, project / "app/addons/node/node_bundle.zip", project / "examples")

    def rpc(self, blob):
        if BOARD:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(8)
                s.connect(SOCKET)
                s.sendall(blob)
                s.shutdown(socket.SHUT_WR)
                with s.makefile("rb") as stream:
                    output = stream.read(262144)
        else:
            p = subprocess.run(
                [
                    NODE,
                    "--no-addons",
                    "--jitless",
                    "--no-warnings",
                    "--max-old-space-size=18",
                    "--max-semi-space-size=1",
                    "--v8-pool-size=1",
                    "node_host.mjs",
                ],
                input=blob,
                cwd=self.work,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            output = p.stdout
        results = [json.loads(line) for line in output.splitlines()]
        self.assertTrue(results)
        for row in results:
            self.assertEqual(row.get("jsonrpc"), "2.0")
            self.assertNotEqual("error" in row, "result" in row)
        return results

    def test_discover_and_execute(self):
        rows = self.rpc(INIT + LIST + DURATION + MEASURE)
        self.assertEqual([r["id"] for r in rows], [1, 2, "duration-id", 4])
        self.assertEqual(rows[0]["result"]["protocolVersion"], VERSION)
        self.assertIn("tools", rows[0]["result"]["capabilities"])
        tools = {x["name"]: x for x in rows[1]["result"]["tools"]}
        self.assertEqual(tools["duration"]["inputSchema"]["required"], ["milliseconds"])
        self.assertEqual(tools["measure"]["inputSchema"]["required"], ["text"])
        self.assertTrue(all(d["annotations"]["readOnlyHint"] for d in tools.values()))
        self.assertIn("1h 2m 3s", rows[2]["result"]["content"][0]["text"])
        self.assertIn("16.00", rows[3]["result"]["content"][0]["text"])
        self.assertFalse(rows[2]["result"]["isError"] or rows[3]["result"]["isError"])

    def test_state_and_notifications(self):
        rows = self.rpc(
            LIST
            + packet("initialize", {}, 7)
            + packet("initialize", dict(HELLO, protocolVersion="unknown"), 8)
            + LIST
            + packet("notifications/initialized")
            + packet("initialize", HELLO, 9)
            + packet("ping", {}, 10)
            + packet("unhandled", {}, 11)
        )
        self.assertEqual([r["id"] for r in rows], [2, 7, 8, 2, 9, 10, 11])
        self.assertEqual(
            [r.get("error", {}).get("code") for r in rows],
            [-32002, -32602, None, -32002, -32600, None, -32601],
        )
        self.assertEqual(rows[2]["result"]["protocolVersion"], VERSION)

    def test_invalid_tool_and_recovery(self):
        rows = self.rpc(
            INIT
            + call("shell", {"command": "irrelevant"}, 2)
            + call("duration", {"milliseconds": 1.5}, 3)
            + call("duration", {"milliseconds": 3, "x": 7}, 4)
            + call("measure", {}, 5)
            + call("measure", {"text": 12}, 6)
            + DURATION
        )
        self.assertEqual(rows[1]["error"]["code"], -32602)
        self.assertTrue(all(x["result"]["isError"] for x in rows[2:6]))
        self.assertIn("1h 2m 3s", rows[-1]["result"]["content"][0]["text"])

    def test_limits_and_framing(self):
        rows = self.rpc(
            b'bad-json\n'
            + INIT
            + call("measure", {"constructor": "bad"}, 2)
            + call("measure", {"text": "z" * 6501}, 3)
            + call("measure", {"text": "12，16，20"}, 4)
            + packet("tools/list", {"cursor": "bad"}, 5)
        )
        self.assertEqual(
            [r.get("error", {}).get("code") for r in rows],
            [-32700, None, -32602, -32602, None, -32602],
        )
        self.assertIn("16.00", rows[4]["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
