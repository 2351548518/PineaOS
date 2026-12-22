"""Self-contained PC/board loopback integration, never contact a configured host."""

import base64
from contextlib import closing, redirect_stdout
import hashlib
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
import community as c
import community_ui as board
import community_page
import extensions
import hosts

LOOP = "127.0.0.1"
TEST_PASSWORD = "temporary-demo-only"
PROMPT = {"title": "临时插件", "summary": "验证", "prompt": "总结关键问题。"}

# Use the real client code and real HTTP endpoints, with a minimal DOM in
# place of a graphical browser. No external dependencies or persisted logins.
NODE = (
    r"""
(()=>{
const config=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const assert=require('node:assert/strict');
const fields={};
class Element {
 constructor(){this.value='';this.children=[]}
 append(...a){this.children.push(...a)}
 replaceChildren(){this.children=[]}
 showModal(){this.open=true}
 close(){this.open=false}
}
const document={getElementById:k=>fields[k]??=new Element(),createElement:()=>new Element()};
const confirm=()=>true;
function fetch(path,opts){
 assert.match(path,/^\/api\/[a-z]+$/);
 const origin='http://127.0.0.1:'+config.port;
 return globalThis.fetch(origin+path,{...opts,headers:{...opts.headers,Origin:origin}});
}
"""
    + community_page.JS
    + r"""
(async()=>{
 $('name').value=config.name;
 $('password').value=config.password;
 await $('login').onclick();
 assert.equal($('me').textContent,config.name);
 if(config.author){
    for (const key of ['title','summary','prompt']) $(key).value=config.post[key];
    await $('review').onclick();
    assert.equal($('check').open,true);
    assert.equal($('publish').disabled,true);
    assert.equal((await api('feed')).items.length,0);
    $('agree').checked=true; $('agree').onchange();
    assert.equal($('publish').disabled,false);
    await $('publish').onclick();
 }
 await load([0]);
 const card=$('feed').children[0];
 assert.equal(card.children[1].textContent,config.post.title);
 assert.equal(card.children[3].children[1].textContent,config.post.prompt);
 assert.equal(card.children[4].children.length,config.author?2:1);
 if(!config.author) await assert.rejects(api('withdraw',{id:1,confirm:true}));
 await $('logout').onclick();
 assert.equal(token,'');
 assert.equal($('previewText').textContent,'');
 assert.equal($('name').value,'');
})().catch(e=>{console.error(e.message);process.exitCode=1});
})();
"""
)


def listener():
    server = socket.socket()
    server.settimeout(6)
    server.bind((LOOP, 0))
    server.listen(1)
    return server


class EndToEnd(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.root.chmod(0o700)
        self.db = self.root / "local.db"
        self.srv = c.server(self.db, 0)
        self.port = self.srv.server_port
        thread = threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.srv.community.close)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.srv.shutdown)

    def api(self, op, fields=None, token="", status=200):
        with closing(HTTPConnection(LOOP, self.port, timeout=5)) as conn:
            conn.request(
                "GET" if fields is None else "POST",
                "/api/" + op,
                json.dumps(fields) if fields is not None else None,
                {"Content-Type": "application/json", "Authorization": "Bearer " + token},
            )
            res = conn.getresponse()
            self.assertEqual(res.status, status)
            return json.loads(res.read())

    def create(self, name):
        return self.api(
            "register", dict(name=name, password=TEST_PASSWORD, invite=self.srv.community.invite)
        )["token"]

    def publish(self, token):
        preview = self.api("preview", PROMPT, token)
        return self.api("publish", dict(nonce=preview["nonce"], confirm=True), token)["id"]

    def test_local_admin_and_live_session_revocation(self):
        def admin(action, subject):
            # Use a second database connection, as in an independent CLI.
            manager = c.Community(self.db)
            with (
                closing(manager),
                patch("builtins.input", return_value=subject),
                patch("getpass.getpass", return_value="demo-replacement"),
                patch.object(sys.stdin, "isatty", return_value=True),
                redirect_stdout(io.StringIO()),
            ):
                c.administer(manager, action, subject)

        old = self.srv.community.invite
        tok = self.create("tester")
        self.assertNotEqual(self.srv.community.invite, old)
        credentials = dict(name="tester", password=TEST_PASSWORD)
        self.api("register", dict(credentials, name="replay", invite=old), status=403)
        for path in ("users", "session", "admin", "invite", "posts", "register"):
            self.api(path, status=404)
        self.api("admin", {"action": "ban"}, tok, 404)
        uid = self.publish(tok)
        admin("hide-post", str(uid))
        self.api(f"file/{uid}", status=404)
        self.assertFalse(self.api("feed")["items"])
        admin("unhide-post", str(uid))
        self.assertEqual(self.api("feed")["items"][0]["id"], uid)
        self.api(f"file/{uid}")
        admin("delete-post", str(uid))
        self.assertFalse(self.api("feed")["items"])
        admin("logout", "tester")
        self.api("preview", PROMPT, tok, 401)
        tok = self.api("login", credentials)["token"]
        admin("ban", "tester")
        self.api("preview", PROMPT, tok, 401)
        self.api("login", credentials, status=401)
        admin("unban", "tester")
        tok = self.api("login", credentials)["token"]
        admin("reset", "tester")
        self.api("preview", PROMPT, tok, 401)
        self.api("login", credentials, status=401)
        tok = self.api("login", dict(credentials, password="demo-replacement"))["token"]
        self.publish(tok)
        admin("delete-user", "tester")
        self.assertFalse(self.api("feed")["items"])
        self.create("tester")
        self.api("preview", PROMPT, tok, 401)

    @unittest.skipUnless(shutil.which("node"), "Node.js 18+ is optional")
    def test_two_pc_roles_with_web_client(self):
        for name, author in (("author", True), ("reader", False)):
            self.create(name)
            data = dict(
                port=self.port, name=name, password=TEST_PASSWORD, author=author, post=PROMPT
            )
            proc = subprocess.run(
                [shutil.which("node"), "-e", NODE],
                capture_output=True,
                timeout=12,
                input=json.dumps(data).encode(),
                cwd=self.root,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace")[:300])

    @unittest.skipUnless(os.name == "nt", "Windows OpenSSH integration")
    def test_pc_to_board_over_real_ssh_reverse_forward(self):
        self._pc_to_board(self.port)

    @unittest.skipUnless(os.name == "nt", "Windows OpenSSH integration")
    def test_remote_community_via_pc_to_board(self):
        """Reach the community via both ssh.exe -R and a second ssh.exe -L."""
        try:
            import paramiko
        except ImportError:
            self.skipTest("Paramiko fixture unavailable")
        tools = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
        if not (tools / "ssh.exe").is_file():
            self.skipTest("Windows OpenSSH is unavailable")
        with closing(listener()) as tmp:
            local = tmp.getsockname()[1]
        ssh = listener()
        self.addCleanup(ssh.close)
        key = paramiko.ECDSAKey.generate()
        pin = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip(
            "="
        )
        trust = self.root / "hub_hosts"
        trust.write_bytes(hosts.match_pin(f"hub {key.get_name()} {key.get_base64()}".encode(), pin))
        host = hosts.Host("临时社区", LOOP, "fixture", ssh.getsockname()[1], pin)
        auth, served, faults = threading.Event(), threading.Event(), []
        target = self.port

        class Hub(paramiko.ServerInterface):
            def check_auth_none(self, username):
                if username != "fixture":
                    return paramiko.AUTH_FAILED
                auth.set()
                return paramiko.AUTH_SUCCESSFUL

            def check_channel_direct_tcpip_request(self, chanid, origin, dest):
                if dest == (LOOP, target):
                    return paramiko.OPEN_SUCCEEDED
                return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

        def serve():
            try:
                with ssh.accept()[0] as sock, closing(paramiko.Transport(sock)) as tr:
                    tr.add_server_key(key)
                    tr.start_server(server=Hub())
                    # The first channel tests the forward without contacting the API.
                    with tr.accept(7) as probe:
                        probe.settimeout(2)
                        probe.sendall(b"R")
                    with tr.accept(7) as ch, socket.socket() as api:
                        ch.settimeout(5)
                        api.settimeout(5)
                        api.connect((LOOP, target))
                        head = b""
                        while b"\r\n\r\n" not in head and len(head) < 4096:
                            data = ch.recv(4096)
                            if not data:
                                break
                            head += data
                        if not head.startswith(b"GET /api/feed HTTP/1.1\r\n"):
                            raise ValueError("unexpected relay request")
                        api.sendall(head)
                        while True:
                            data = api.recv(8192)
                            if not data:
                                break
                            ch.sendall(data)
                        served.set()
            except Exception as exc:
                faults.append(type(exc).__name__)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        args = hosts.command(tools, host, "relay", trust)
        self.assertEqual(args[args.index("-L") + 1], "127.0.0.1:18789:127.0.0.1:18789")
        args[args.index("-L") + 1] = f"{LOOP}:{local}:{LOOP}:{target}"
        for option in (
            "BatchMode=yes",
            "PubkeyAuthentication=no",
            "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no",
            "IdentityAgent=none",
            "IdentityFile=none",
        ):
            args[1:1] = ["-o", option]
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            cwd=self.root,
        )
        try:
            self.assertTrue(auth.wait(5), faults)
            # auth fires before ssh.exe binds -L. A bind probe can win that
            # race and make ExitOnForwardFailure abort the client with 255.
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                self.assertIsNone(proc.poll(), faults)
                with socket.socket() as probe:
                    probe.settimeout(2)
                    try:
                        probe.connect((LOOP, local))
                    except ConnectionRefusedError:
                        time.sleep(0.02)
                        continue
                    self.assertEqual(probe.recv(1), b"R", faults)
                    break
            else:
                self.fail(f"loopback relay did not become ready: {faults}")
            self._pc_to_board(local)
            self.assertTrue(served.wait(2), faults)
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=4)
            thread.join(2)
        self.assertFalse(faults, faults)

    def _pc_to_board(self, destination):
        try:
            import paramiko
        except ImportError:
            self.skipTest("Paramiko fixture unavailable")
        tools = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
        if not (tools / "ssh.exe").is_file():
            self.skipTest("Windows OpenSSH is unavailable")
        self.publish(self.create("author"))
        # Two random loopback ports substitute for the physical SSH listener
        # and the board's port. This fixture accepts exactly one client and
        # one fixed loopback forwarding request. No shell channel exists.
        ssh, forwarded = listener(), listener()
        self.addCleanup(ssh.close)
        self.addCleanup(forwarded.close)
        board_port = forwarded.getsockname()[1]
        ready, faults = threading.Event(), []
        key = paramiko.ECDSAKey.generate()
        pin = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip(
            "="
        )
        config = hosts.Host("临时设备", LOOP, "fixture", ssh.getsockname()[1], pin)
        trust = self.root / "fixture_hosts"
        raw = f"local {key.get_name()} {key.get_base64()}".encode()
        trust.write_bytes(hosts.match_pin(raw, pin))

        class Fixture(paramiko.ServerInterface):
            def check_auth_none(self, username):
                return paramiko.AUTH_SUCCESSFUL if username == "fixture" else paramiko.AUTH_FAILED

            def check_port_forward_request(self, address, port):
                if (address, port) != (LOOP, board_port):
                    return False
                ready.set()
                return port

        def bridge():
            try:
                with (
                    ssh.accept()[0] as incoming,
                    closing(paramiko.Transport(incoming)) as transport,
                ):
                    transport.add_server_key(key)
                    transport.start_server(server=Fixture())
                    with forwarded.accept()[0] as browser:
                        browser.settimeout(5)
                        with transport.open_forwarded_tcpip_channel(
                            browser.getpeername(), (LOOP, board_port)
                        ) as ch:
                            ch.settimeout(5)
                            head = b""
                            while b"\r\n\r\n" not in head and len(head) < 4096:
                                chunk = browser.recv(4096)
                                if not chunk:
                                    break
                                head += chunk
                            if not head.startswith(b"GET /api/feed HTTP/1.1\r\n"):
                                raise ValueError("unexpected board request")
                            ch.sendall(head)
                            while True:
                                chunk = ch.recv(8192)
                                if not chunk:
                                    break
                                browser.sendall(chunk)
            except Exception as exc:
                faults.append(type(exc).__name__)

        thread = threading.Thread(target=bridge, daemon=True)
        thread.start()
        args = hosts.command(tools, config, "community", trust)
        self.assertEqual(args[args.index("-R") + 1], "127.0.0.1:18789:127.0.0.1:18789")
        args[args.index("-R") + 1] = f"{LOOP}:{board_port}:{LOOP}:{destination}"
        for option in (
            "BatchMode=yes",
            "PubkeyAuthentication=no",
            "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no",
            "IdentityAgent=none",
            "IdentityFile=none",
        ):
            args[1:1] = ["-o", option]
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            cwd=self.root,
        )
        try:
            self.assertTrue(ready.wait(6), faults)
            connect = socket.create_connection

            def local_only(address, *a, **kw):
                # Preserve the service Host header despite separate ephemeral ports.
                self.assertEqual(address, (LOOP, self.port))
                return connect((LOOP, board_port), *a, **kw)

            with (
                patch.object(board, "PORT", self.port),
                patch.object(socket, "create_connection", local_only),
            ):
                rows, cursor = board.fetch()
            self.assertEqual((len(rows), cursor), (1, 0))
            self.assertEqual(rows[0]["instruction"], PROMPT["prompt"])
            with patch.object(extensions, "STATE", self.root):
                item = extensions.Library(None, "1")._import(rows[0])
                self.assertFalse(item["enabled"])
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=4)
            thread.join(2)
        self.assertFalse(faults, faults)


if __name__ == "__main__":
    unittest.main()
