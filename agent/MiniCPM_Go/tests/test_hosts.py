"""Offline host-manager tests. No real host, config, account or key access."""

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import hosts as h

TOOLS = Path("OpenSSH")
TYPE = b"ssh-ed25519"
BLOB = len(TYPE).to_bytes(4, "big") + TYPE + b"\0\0\0 " + bytes(range(32))
PIN = "SHA256:" + base64.b64encode(hashlib.sha256(BLOB).digest()).decode().rstrip("=")
REPLY = b"fake.invalid " + TYPE + b" " + base64.b64encode(BLOB) + b"\n"
HOST = h.Host("Linux", "fake.invalid", "alice", 2222)


def setUpModule():
    pin = "SHA256:" + "X" * 43
    state = patch.multiple(
        h, BOARD=h.Host("松果 CAM", "board.invalid", "root", pin=pin), BOARD_PIN=pin
    )
    state.start()
    unittest.addModuleCleanup(state.stop)


class Book(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.book = Path(work.name) / "state" / "hosts.json"

    def test_workbench_and_installer_share_the_same_pin(self):
        import board
        import board_identity

        self.assertEqual(
            (h.HOST, h.USER, board.HOST, board.HOST_KEY),
            (
                board_identity.HOST,
                board_identity.USER,
                board_identity.HOST,
                board_identity.HOST_KEY,
            ),
        )
        self.assertIs(board.require_board, h.require_board)

    def test_missing_pin_rejected_before_socket(self):
        import board

        with patch.object(board.socket, "create_connection") as dial:
            for pin in ("", "SHA256:bad"):
                with self.assertRaises(ValueError), board.connect("board.invalid", pin):
                    self.fail("connected without a valid pin")
            dial.assert_not_called()

    def test_add_select_edit_remove_without_secrets(self):
        hosts, i = h.load_book(self.book)
        self.assertEqual((hosts, i), ([h.BOARD], 0))
        hosts.append(HOST)
        hosts[0] = h.replace(h.BOARD, host="192.0.2.1")
        h.save_book(self.book, hosts, 1)
        self.assertEqual(h.load_book(self.book), (hosts, 1))
        self.assertEqual(
            set(json.loads(self.book.read_text(encoding="utf8"))["hosts"][0]),
            {"name", "host", "user", "port", "pin", "alias"},
        )
        h.save_book(self.book, hosts[:1], 0)
        self.assertEqual(h.load_book(self.book)[0], hosts[:1])

    def test_reject_duplicate_names_changed_identity_and_wrong_index(self):
        for book, selected in (
            ([h.BOARD, h.BOARD], 0),
            ([h.BOARD], -1),
            ([h.BOARD], True),
            ([h.replace(h.BOARD, pin=PIN)], 0),
            ([h.replace(h.BOARD, user="x")], 0),
        ):
            with self.assertRaises(ValueError):
                h.save_book(self.book, book, selected)
        self.assertFalse(self.book.exists())

    def test_corrupt_files_are_not_rewritten_or_echoed(self):
        self.book.parent.mkdir()
        for data in ('{"hosts":[{"password":"private"}],"selected":0}', 'broken private'):
            self.book.write_text(data, encoding="utf8")
            with self.assertRaises(ValueError) as problem:
                h.load_book(self.book)
            self.assertNotIn("private", str(problem.exception))
            self.assertEqual(self.book.read_text(encoding="utf8"), data)

    def test_injection_and_invalid_fields(self):
        for host in (
            "-oProxyCommand=bad",
            "x y",
            "user@host",
            "host:23",
            "a\nb",
            "a,b",
            "a%h",
            "192.0.2.0/24",
            "$(x)",
            "a;b",
            "a|b",
            "a&b",
            "::1%scope",
        ):
            with self.subTest(host=host), self.assertRaises(ValueError):
                h.Host("test", host, "alice")
        for change in (
            dict(port=0),
            dict(port=65536),
            dict(port=True),
            dict(user="-bad"),
            dict(alias=True),
            dict(user="a b"),
            dict(name="xx\n"),
            dict(pin="abc"),
        ):
            with self.assertRaises(ValueError):
                h.replace(HOST, **change)


class Connection(unittest.TestCase):
    def test_keyscan_pin_never_trusts_a_hostname_or_unmatched_key(self):
        self.assertEqual(
            h.match_pin(b"# banner\nx ssh-rsa !!!\n" + REPLY, PIN),
            REPLY.replace(b"fake.invalid", b"go-pinned"),
        )
        for output in (b"", b"header", REPLY.replace(TYPE, b"ssh-rsa"), REPLY + b"unknown"):
            with self.assertRaises(ValueError):
                h.match_pin(output, PIN if output != REPLY + b"unknown" else h.BOARD_PIN)

    def test_identity_check_is_single_target_and_noninteractive(self):
        with patch.object(subprocess, "run", return_value=Mock(stdout=REPLY)) as invoke:
            self.assertIsNone(h.public_key(HOST, TOOLS))
            invoke.assert_not_called()
            h.public_key(h.replace(HOST, pin=PIN), TOOLS)
            argv = invoke.call_args.args[0]
            self.assertEqual(argv[-1], "fake.invalid")
            self.assertEqual(argv[argv.index("-p") + 1], "2222")
            self.assertFalse(invoke.call_args.kwargs["shell"])
            self.assertEqual(invoke.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_windows_kex_fallback_only_reads_matching_public_key(self):
        paramiko = MagicMock()
        transport = paramiko.Transport.return_value
        key = transport.get_remote_server_key.return_value
        key.get_name.return_value = TYPE.decode()
        key.get_base64.return_value = base64.b64encode(BLOB).decode()
        result = Mock(stdout=b"", stderr=b"choose_kex: unsupported KEX method")
        with (
            patch.object(subprocess, "run", return_value=result),
            patch.dict(sys.modules, paramiko=paramiko),
            patch("socket.create_connection"),
        ):
            self.assertTrue(h.public_key(h.replace(HOST, pin=PIN), TOOLS).startswith(b"go-pinned "))
            transport.close.assert_called_once()
            transport.auth_password.assert_not_called()
            transport.auth_publickey.assert_not_called()
            with self.assertRaises(ValueError):
                h.public_key(h.replace(HOST, pin=h.BOARD_PIN), TOOLS)

    def test_community_directions_and_preflight(self):
        host = h.replace(HOST, pin=PIN)
        for kind, flag in (("community", "-R"), ("relay", "-L")):
            for bad in (HOST, h.Host("Test", "alias", alias=True)):
                with self.assertRaises(ValueError):
                    h.command(TOOLS, bad, kind)
            cmd = h.command(TOOLS, host, kind, Path("known"))
            self.assertEqual(
                cmd[-6:], ["-N", "-T", flag, "127.0.0.1:18789:127.0.0.1:18789", "--", HOST.host]
            )
            self.assertIn("ExitOnForwardFailure=yes", cmd)
            self.assertNotIn("ClearAllForwardings=yes", cmd)
        with patch("socket.socket") as sock, patch.object(h, "public_key") as key:
            bind = sock.return_value.__enter__.return_value.bind
            bind.side_effect = OSError()
            with self.assertRaisesRegex(ValueError, "端口"):
                h.prepare(host, TOOLS, "relay")
            key.assert_not_called()
            bind.side_effect = None
            h.prepare(host, TOOLS, "relay")
            bind.assert_called_with(("127.0.0.1", 18789))
            key.assert_called_once_with(host, TOOLS)

    def test_direct_and_alias_pty(self):
        args = h.command(TOOLS, HOST, "shell")
        self.assertEqual(args[-3:], ["-tt", "--", HOST.host])
        for option in (
            "User=alice",
            "Port=2222",
            "-F",
            "none",
            "ForwardAgent=no",
            "ClearAllForwardings=yes",
            "StrictHostKeyChecking=ask",
        ):
            self.assertIn(option, args)
        alias = h.Host("测试", "lab_a", alias=True)
        args = h.command(TOOLS, alias, "shell")
        self.assertNotIn("-F", args)
        self.assertFalse(any(a.startswith(("User=", "Port=")) for a in args))
        self.assertEqual(args[-1], "lab_a")
        self.assertEqual(h.command(TOOLS, HOST, "status")[-1], h.STATUS)
        with self.assertRaises(ValueError):
            h.command(TOOLS, HOST, "run")

    def test_pin_applies_to_all_operations(self):
        for kind in h.KINDS:
            with self.assertRaises(ValueError):
                h.command(TOOLS, h.BOARD, kind)
            args = h.command(
                TOOLS, h.BOARD, kind, Path("demo dir/hosts"), Path("name"), "/tmp/name"
            )
            self.assertIn("HostKeyAlias=go-pinned", args)
            self.assertIn("GlobalKnownHostsFile=none", args)
            self.assertIn('UserKnownHostsFile="demo dir/hosts"', args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertNotIn("-O", args)

    def test_transfer_arguments_are_literal(self):
        host = h.replace(HOST, host="2001:db8::2")
        self.assertEqual(h.command(TOOLS, host, "sftp")[-1], "[2001:db8::2]")
        args = h.command(TOOLS, host, "upload", local=Path("-flag + x.txt"), remote="/tmp/测试.txt")
        self.assertEqual(args[-3:], ["--", "./-flag + x.txt", "[2001:db8::2]:/tmp/测试.txt"])
        args = h.command(TOOLS, host, "download", remote="/home/alice/readme")
        self.assertEqual(args[-2:], ["[2001:db8::2]:/home/alice/readme", "./payload"])
        for value in (
            "",
            "/",
            "/a/",
            "relative",
            "/a:b",
            "/foo;uname",
            "/tmp/*",
            "/x/../a",
            "/tmp/x\n",
            "/x\\z",
            "/tmp/-f -q",
            "/tmp/<x",
            "/tmp/$(command)",
        ):
            with self.assertRaises(ValueError):
                h.remote_path(value)

    @unittest.skipUnless(os.name == "nt", "Windows OpenSSH only")
    def test_openssh_offline_config_only(self):
        # -G prints effective options and exits before any connection or authentication.
        # -F none bypasses all local user and machine SSH config.
        tools = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
        if not (tools / "ssh.exe").is_file():
            self.skipTest("OpenSSH client not installed")
        args = h.command(tools, h.replace(HOST, pin=PIN), "shell", Path("demo dir/hosts"))
        data = subprocess.run(
            [args[0], "-G", *args[1:]],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=5,
            check=True,
        ).stdout
        self.assertIn("hostname fake.invalid", data)
        self.assertIn("requesttty force", data)
        self.assertIn("hostkeyalias go-pinned", data)
        self.assertIn("userknownhostsfile demo dir/hosts", data)
        self.assertIn("port 2222", data)


class LifeCycle(unittest.TestCase):
    def test_download_staged_until_success_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "result.bin"
            for overwrite in (False, True):
                job = h.Session(HOST, "download", local, "/tmp/test.bin")
                job.temp = tempfile.TemporaryDirectory(dir=tmp)
                (Path(job.temp.name) / "payload").write_bytes(b"other" if overwrite else b"safe")
                job.proc = Mock()
                job.proc.poll.return_value = 0
                if overwrite:
                    with self.assertRaises(ValueError):
                        job.poll(TOOLS)
                    job.finish("cancel")
                else:
                    job.poll(TOOLS)
                self.assertEqual(local.read_bytes(), b"safe")
                self.assertTrue(job.done)
                self.assertIsNone(job.temp)

    def test_new_console_and_disconnect_only_own_process(self):
        job = h.Session(h.replace(HOST, pin=PIN), "shell")
        with (
            patch.object(subprocess, "CREATE_NEW_CONSOLE", 16, create=True),
            patch.object(subprocess, "Popen") as popen,
        ):
            job.start(TOOLS, h.match_pin(REPLY, PIN))
            directory = Path(job.trust.name)
            self.assertTrue((directory / "known_hosts").is_file())
            self.assertFalse(popen.call_args.kwargs["shell"])
            self.assertTrue(popen.call_args.kwargs["close_fds"])
            self.assertEqual(popen.call_args.kwargs["creationflags"], 16)
            popen.return_value.poll.return_value = None
            job.disconnect()
            popen.return_value.terminate.assert_called_once()
            self.assertFalse(directory.exists())
            self.assertTrue(job.done)

    def test_cancel_during_pin_check_never_opens_terminal(self):
        job = h.Session(h.BOARD, "shell")
        job.future = Mock()
        job.disconnect()
        with patch.object(subprocess, "Popen") as popen:
            job.poll(TOOLS)
            job.future.cancel.assert_called_once()
            popen.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows desktop only")
    def test_hidden_window_has_controls_and_is_offline_on_start(self):
        import tkinter as tk

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        root.withdraw()
        labels = []

        def collect(parent):
            for child in parent.winfo_children():
                if child.winfo_class() == "TButton":
                    labels.append(child.cget("text"))
                collect(child)

        def inspect():
            try:
                collect(root)
            finally:
                root.destroy()

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, LOCALAPPDATA=tmp),
            patch.object(tk, "Tk", return_value=root),
            patch("tkinter.messagebox.showerror") as error,
            patch.object(subprocess, "Popen") as popen,
        ):
            root.after(5, inspect)
            code = h.main()
            if error.called:
                self.skipTest("OpenSSH client unavailable")
            self.assertEqual(code, 0)
            self.assertTrue(
                {
                    "新建终端",
                    "上传",
                    "下载",
                    "文件管理",
                    "系统状态",
                    "断开所选",
                    "远端社区",
                    "板端社区",
                }
                <= set(labels)
            )
            popen.assert_not_called()
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
