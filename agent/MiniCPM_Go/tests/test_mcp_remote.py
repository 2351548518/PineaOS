"""Exercise the same Node client over loopback only. No credentials or external servers."""

import http.server
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import threading
import unittest

MODULE = Path(__file__).resolve().parents[1] / "native" / "agent" / "mcp"
NODE = shutil.which("node")
if not NODE and Path("/opt/pineacam/minicpm-go/node").exists():
    NODE = "/opt/pineacam/minicpm-go/node"


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_DELETE(self):
        self.server.deletes.append(self.headers.get("mcp-session-id"))
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        req = json.loads(raw)
        sr = self.server
        sr.calls.append((req, dict(self.headers)))
        verb = req["method"]
        headers = {"Content-Type": "application/json"}
        if sr.mode == "redirect":
            self.send_response(302)
            self.send_header(
                "Location", "http://127.0.0.1:" + str(sr.server_port) + "/not-followed"
            )
            self.end_headers()
            return
        if verb == "initialize":
            answer = dict(
                protocolVersion="2025-11-25",
                capabilities=dict(tools={}),
                serverInfo=dict(name="fixture", version="1"),
            )
            headers["Mcp-Session-Id"] = "abc123"
        elif verb == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
            return
        elif verb == "tools/list":
            if req.get("params", {}).get("cursor") is None:
                answer = dict(
                    tools=[dict(name="hidden", inputSchema=dict(type="object"))], nextCursor="p2"
                )
            else:
                answer = dict(
                    tools=[
                        dict(
                            name="stock.check",
                            description="untrusted server text",
                            annotations=dict(readOnlyHint=True),
                            inputSchema=dict(
                                type="object",
                                properties={"sku": dict(type="string")},
                                required=["sku"],
                            ),
                        )
                    ]
                )
                if sr.mode == "changed":
                    answer["tools"][0]["inputSchema"]["properties"]["sku"]["maxLength"] = 12
                if sr.mode == "destructive":
                    answer["tools"][0]["annotations"]["destructiveHint"] = True
                if sr.mode == "cursor":
                    answer["nextCursor"] = "p2"
        elif verb == "tools/call":
            answer = dict(
                content=[dict(type="text", text="合成库存 12")], isError=sr.mode == "error"
            )
        else:
            self.send_error(400)
            return
        body = json.dumps(
            dict(id=req["id"] + int(sr.mode == "id"), jsonrpc="2.0", result=answer),
            ensure_ascii=False,
        )
        if sr.mode == "sse" and verb != "initialize":
            headers["Content-Type"] = "text/event-stream; charset=UTF-8"
            body = (
                ': keepalive\n\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\nevent: message\r\ndata: '
                + body
                + '\r\n\r\n'
            )
        self.send_response(200)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body.encode())


@unittest.skipUnless(
    NODE and (os.name == "nt" or os.geteuid() == 0),
    "Needs PC Node or an administrator-owned temporary fixture",
)
class Mcp52(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
        cls.addClassCleanup(cls.http.server_close)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.http.shutdown)

    def setUp(self):
        self.http.calls = []
        self.http.deletes = []
        self.http.mode = "ok"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        shutil.copyfile(MODULE / "remote.mjs", self.work / "remote.mjs")
        self.target = dict(
            enabled=True,
            loopback=True,
            sessions=["3"],
            ip="127.0.0.1",
            url=f"http://127.0.0.1:{self.http.server_port}/mcp",
            tools={
                "inventory": dict(
                    name="stock.check",
                    description="查看库存",
                    readOnly=True,
                    fields=dict(sku="string"),
                )
            },
        )
        self.policy = dict(enabled=True, servers={"fixture": self.target})
        self.packet = dict(sid="3", service="fixture", granted=dict(sku="A12"))

    def run_agent(self, action="offer", **opts):
        (self.work / "remote-policy.json").write_text(json.dumps(self.policy), encoding="utf-8")
        msg = json.dumps({**self.packet, "action": action, **opts}, ensure_ascii=False) + "\n"
        p = subprocess.run(
            [
                NODE,
                "--permission",
                "--allow-fs-read=" + str(self.work),
                "--no-addons",
                "--jitless",
                "--no-warnings",
                "--max-old-space-size=20",
                "--max-semi-space-size=1",
                str(self.work / "remote.mjs"),
            ],
            cwd=self.work,
            input=msg.encode(),
            capture_output=True,
            timeout=11,
        )
        self.assertEqual(p.returncode, 0, p.stderr[:450])
        return json.loads(p.stdout)

    def test_never_sends_without_permission(self):
        self.assertEqual(self.run_agent(sid="8"), dict(error="denied"))
        self.policy["enabled"] = False
        self.assertEqual(self.run_agent(), dict(error="disabled"))
        self.policy["enabled"] = True
        self.target["loopback"] = False
        self.assertEqual(self.run_agent(), dict(error="endpoint"))
        self.assertEqual(self.http.calls, [])

    def test_arguments(self):
        for value in ({"sku": "foo", "other": 2}, {"sku": 123}, {"sku": {"unsafe": 5}}):
            self.assertEqual(self.run_agent(granted=value), dict(error="arguments"))
        self.assertEqual(self.http.calls, [])

    def test_json_and_sse(self):
        for typ in ["json", "sse"]:
            self.http.mode = typ
            offer = self.run_agent()
            self.assertEqual(
                offer.get("tools"), [dict(key="inventory", description="查看库存")], offer
            )
            reply = self.run_agent("call", lease=offer["lease"], name="inventory")
            self.assertEqual(reply, {"text": "合成库存 12"})
            calls = [q for q, h in self.http.calls if q["method"] == "tools/call"]
            self.assertEqual(
                calls[-1]["params"], dict(name="stock.check", arguments={"sku": "A12"})
            )
            for q, h in self.http.calls:
                h = {k.lower(): v for k, v in h.items()}
                self.assertNotIn("authorization", h)
                self.assertNotIn("granted", q)
                self.assertNotIn("sid", q)
                if q["method"] != "initialize":
                    self.assertEqual(h["mcp-session-id"], "abc123")
                    self.assertEqual(h["mcp-protocol-version"], "2025-11-25")
        self.assertEqual(self.http.deletes, ["abc123"] * 4)

    def test_discovery_without_call(self):
        offer = self.run_agent(granted=None)
        listing = self.run_agent("list", lease=offer["lease"], granted=None)
        self.assertEqual(listing["tools"], offer["tools"])
        self.assertEqual(
            self.run_agent("call", name="inventory", lease=offer["lease"], granted=None),
            {"error": "arguments"},
        )
        self.assertFalse(any(q["method"] == "tools/call" for q, h in self.http.calls))

    def test_changed_and_revoked(self):
        offer = self.run_agent()
        self.assertEqual(
            self.run_agent("call", lease=offer["lease"], name="inventory", granted={"sku": "A90"}),
            {"error": "changed"},
        )
        self.http.mode = "changed"
        self.assertEqual(
            self.run_agent("call", lease=offer["lease"], name="inventory"), {"error": "changed"}
        )
        self.target["enabled"] = False
        self.assertEqual(
            self.run_agent("call", lease=offer["lease"], name="inventory"), {"error": "denied"}
        )
        self.assertFalse(any(q["method"] == "tools/call" for q, h in self.http.calls))

    def test_protocol_failures(self):
        for mode, code in [
            ("id", "response"),
            ("cursor", "cursor"),
            ("destructive", "unavailable"),
            ("redirect", "http"),
        ]:
            self.http.mode = mode
            self.assertEqual(self.run_agent(), dict(error=code))
        self.http.mode = "error"
        offer = self.run_agent()
        self.assertEqual(
            self.run_agent("call", lease=offer["lease"], name="inventory"), dict(error="tool")
        )
        self.assertEqual(sum(q["method"] == "tools/call" for q, h in self.http.calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
