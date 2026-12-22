"""Two SSH handshakes over one loopback socket. No device or personal SSH material."""

from contextlib import closing
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hosts

LOOP = "127.0.0.1"
TARGET = "127.0.0.2"
REPLY = b"fixture: Linux, uptime 60, free 512 MiB, disk 2 GiB\n"


@unittest.skipUnless(os.name == "nt", "Windows OpenSSH integration")
class ProxyJump(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
        if not (cls.tools / "ssh.exe").is_file():
            raise unittest.SkipTest("Windows OpenSSH unavailable")
        try:
            import paramiko
        except ImportError:
            raise unittest.SkipTest("Optional Paramiko fixture unavailable")
        cls.ssh = paramiko

    def fixture(self, wrong=""):
        ssh = self.ssh
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        jump = socket.socket()
        self.addCleanup(jump.close)
        jump.bind((LOOP, 0))
        jump.settimeout(6)
        jump.listen(1)
        hop_port = jump.getsockname()[1]
        # Reserve a non-listening endpoint so a direct connection cannot work.
        # The second SSH transport is nested inside the direct-tcpip channel.
        reserved = socket.socket()
        self.addCleanup(reserved.close)
        reserved.bind((LOOP, 0))
        dest_port = reserved.getsockname()[1]
        keys = {name: ssh.ECDSAKey.generate() for name in ("hop", "dest", "wrong")}
        known = []
        for name in ("hop", "dest"):
            key = keys["wrong" if name == wrong else name]
            known.append(f"test-{name} {key.get_name()} {key.get_base64()}\n")
        (root / "fixture_hosts").write_text("".join(known), encoding="ascii")
        (root / "fixture.conf").write_text(
            f"""Host {TARGET}
    HostName {LOOP}
    HostKeyAlias test-dest
    Port {dest_port}
    User dest
    ProxyJump hop@{LOOP}:{hop_port}
Host {LOOP}
    HostName {LOOP}
    HostKeyAlias test-hop
    Port {hop_port}
    User hop
Host *
    ConnectTimeout 4
    BatchMode yes
    IdentityFile none
    IdentityAgent none
    PubkeyAuthentication no
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    HostbasedAuthentication no
    ForwardAgent no
    ForwardX11 no
    StrictHostKeyChecking yes
    CheckHostIP no
    GlobalKnownHostsFile none
    UserKnownHostsFile fixture_hosts
    UpdateHostKeys no
    VerifyHostKeyDNS no
    ControlPath none
    PermitLocalCommand no
""",
            encoding="ascii",
        )
        events, errors = [], []
        requested = threading.Event()
        # OpenSSH can reset the test socket on expected rejection. Keep
        # fixture transport diagnostics separate from the assertion result.
        log = logging.getLogger("pineacam.fixture.proxyjump")
        self.addCleanup(setattr, log, "propagate", log.propagate)
        log.propagate = False
        handler = logging.NullHandler()
        log.addHandler(handler)
        self.addCleanup(log.removeHandler, handler)

        class Server(ssh.ServerInterface):
            def __init__(self, name):
                self.name = name

            def check_auth_none(self, name):
                if name != self.name:
                    return ssh.AUTH_FAILED
                events.append("auth-" + name)
                return ssh.AUTH_SUCCESSFUL

            def check_channel_direct_tcpip_request(self, chanid, origin, destination):
                if self.name != "hop" or chanid != 0 or destination != (LOOP, dest_port):
                    return ssh.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
                events.append("forward")
                return ssh.OPEN_SUCCEEDED

            def check_channel_request(self, kind, chanid):
                if self.name != "dest" or chanid != 0 or kind != "session":
                    return ssh.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
                return ssh.OPEN_SUCCEEDED

            def check_channel_pty_request(self, channel, *args):
                events.append("tty")
                return True

            def check_channel_exec_request(self, channel, command):
                # Acknowledge exactly the status query. Never execute bytes.
                if command != hosts.STATUS.encode("ascii"):
                    return False
                events.append("status")
                requested.set()
                return True

        def accept(stream, name):
            stream.settimeout(5)
            transport = ssh.Transport(stream)
            try:
                transport.set_log_channel(log.name)
                transport.add_server_key(keys[name])
                transport.start_server(server=Server(name))
                return transport
            except BaseException:
                transport.close()
                raise

        def serve():
            try:
                with jump.accept()[0] as client, closing(accept(client, "hop")) as hop:
                    tunnel = hop.accept(5)
                    if tunnel is None:
                        return
                    with closing(tunnel), closing(accept(tunnel, "dest")) as dest:
                        channel = dest.accept(5)
                        if channel is None:
                            return
                        with closing(channel):
                            if not requested.wait(4):
                                return
                            channel.sendall(REPLY)
                            channel.send_exit_status(0)
                            channel.shutdown_write()
                        dest.join(2)
            except Exception as exc:
                errors.append(type(exc).__name__)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        alias = hosts.Host("测试主机", TARGET, alias=True)
        cmd = hosts.command(self.tools, alias, "status")
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertEqual(cmd[-4:], ["-tt", "--", TARGET, hosts.STATUS])
        cmd[1:1] = ["-F", "fixture.conf"]
        # ProxyJump launches its own ssh.exe. Limit the search path to Windows.
        env = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "COMSPEC", "ProgramData", "SYSTEMDRIVE")
            if k in os.environ
        }
        env.update(
            PATH=f"{self.tools};{self.tools.parent}",
            USERPROFILE=str(root),
            HOME=str(root),
            TEMP=str(root),
            TMP=str(root),
        )
        try:
            result = subprocess.run(
                cmd,
                cwd=root,
                env=env,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=10,
                shell=False,
            )
        finally:
            jump.close()
            thread.join(6)
        self.assertFalse(thread.is_alive())
        detail = (events, errors, result.stderr.decode(errors="replace")[:550])
        if wrong:
            self.assertNotEqual(result.returncode, 0, detail)
            self.assertIn(b"Host key verification failed", result.stderr, detail)
            self.assertFalse(result.stdout, detail)
            self.assertEqual(events, [] if wrong == "hop" else ["auth-hop", "forward"], detail)
        else:
            self.assertEqual(result.returncode, 0, detail)
            self.assertEqual(result.stdout.replace(b"\r\n", b"\n"), REPLY, detail)
            self.assertEqual(events, ["auth-hop", "forward", "auth-dest", "tty", "status"], detail)
            self.assertFalse(errors, detail)

    def test_status_via_proxyjump(self):
        self.fixture()

    def test_wrong_jump_identity(self):
        self.fixture("hop")

    def test_wrong_target_identity(self):
        self.fixture("dest")


if __name__ == "__main__":
    unittest.main()
