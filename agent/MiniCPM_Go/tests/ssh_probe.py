"""Exercise the board's installed SSH UI on loopback. Decline before login."""

import subprocess, sys, time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "app")
    if "--stage" in sys.argv
    else "/maixapp/apps/minicpm_go",
)
import console


def probe(sftp=False):
    fingerprint = subprocess.check_output(
        ["/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub"], text=True
    ).split()[1]
    make_command = console.command

    def isolated(*args):
        cmd = make_command(*args)
        # Ignore persistent host records for the synthetic first-connection check.
        opt = next(i for i, arg in enumerate(cmd) if arg.startswith("UserKnownHostsFile="))
        cmd[opt] = "UserKnownHostsFile=/dev/null"
        cmd[opt + 1 : opt + 1] = [
            "-o",
            "GlobalKnownHostsFile=/dev/null",
            "-o",
            "HostKeyAlgorithms=ssh-ed25519",
            "-o",
            "PasswordAuthentication=no",
            "-o",
            "PubkeyAuthentication=no",
        ]
        return cmd

    with patch.object(console, "command", isolated):
        sh = console.Console("probe@127.0.0.1:22", sftp=sftp)
    try:
        until = time.monotonic() + 9
        declined = False
        while sh.fd is not None and time.monotonic() < until:
            sh.drain()
            if "continue connecting" in sh.buf and not declined:
                assert fingerprint in sh.buf, "unexpected key"
                assert "continue connecting" in " ".join(sh.lines()[-9:])
                sh.write("no\r")
                declined = True
            time.sleep(0.04)
        assert declined and sh.fd is None and "verification failed" in sh.buf, sh.buf[-300:]
        assert "password:" not in sh.buf.lower()
        print(
            "PASS",
            "SFTP" if sftp else "SSH",
            "local host verification, decline, disconnect without login",
        )
    finally:
        sh.close()


def transfer():
    # Local SFTP transport (-D) never connects to a real account. In the test
    # only, run both sides inside the same isolated PrivateTmp namespace.
    make_command = console.command

    def isolated(*args):
        cmd = make_command(*args)
        return cmd[: cmd.index("/usr/bin/sftp") + 1] + ["-D", "/usr/lib/openssh/sftp-server"]

    with patch.object(console, "command", isolated):
        sh = console.Console("probe@localhost", sftp=True)
    try:

        def wait(pattern):
            until = time.monotonic() + 5
            while sh.fd is not None and time.monotonic() < until:
                sh.drain()
                if pattern in sh.buf:
                    return
                time.sleep(0.05)
            raise RuntimeError(sh.buf[-240:])

        wait("sftp>")
        sh.write("!printf synthetic-board-test > /tmp/source.txt\r")
        sh.write("put /tmp/source.txt /tmp/sample.conf\r")
        wait("Uploading")
        sh.write("get /tmp/sample.conf /tmp/roundtrip\r")
        wait("Fetching")
        sh.write("!cmp /tmp/source.txt /tmp/roundtrip && echo TRANSFER-$(expr 21 + 21)\r")
        wait("TRANSFER-42")
        print("PASS private local SFTP upload, download and byte equality")
    finally:
        sh.close()


if __name__ == "__main__":
    probe()
    probe(True)
    transfer()
