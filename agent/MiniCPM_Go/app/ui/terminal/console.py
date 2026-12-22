"""Interactive PTY created only by a deliberate on-device action. Never a model tool."""

import codecs
import os
import re
import subprocess
import time

HOST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}@[A-Za-z0-9][A-Za-z0-9.-]{0,190}")
CSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


def endpoint(value):
    value = value.strip()
    host, sep, port = value.partition(":")
    if not HOST.fullmatch(host) or (
        sep
        and (
            not port.isascii() or not port.isdigit() or len(port) > 5 or not 1 <= int(port) <= 65535
        )
    ):
        raise ValueError("格式为 user@host 或 user@host:端口")
    return host, port or "22"


def command(unit, remote="", sftp=False):
    if sftp and not remote:
        raise ValueError("请先选择 SFTP 主机")
    # The shell runs as an isolated uid. Its only persistent writable state
    # is its own HOME. No agent-supplied arguments, no inherited credentials.
    home = "/var/lib/minicpm-go-console"
    args = [
        "/usr/bin/systemd-run",
        "--quiet",
        "--collect",
        "--wait",
        "--pty",
        "--service-type=exec",
        "--unit=" + unit,
        "--setenv=HOME=" + home,
        "--setenv=TERM=dumb",
        "--setenv=LANG=C.UTF-8",
    ]
    for prop in (
        "DynamicUser=yes",
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "ProtectHome=yes",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "ProtectKernelTunables=yes",
        "ProtectControlGroups=yes",
        "ProtectKernelModules=yes",
        "CapabilityBoundingSet=",
        "StateDirectory=minicpm-go-console",
        "StateDirectoryMode=0700",
        "WorkingDirectory=" + home,
        "UMask=0077",
        "RuntimeMaxSec=1800",
        "TimeoutStopSec=2",
        "TasksMax=24",
        "MemoryMax=72M",
        "RestrictSUIDSGID=yes",
        "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX",
    ):
        args += ["-p", prop]
    if remote:
        host, port = endpoint(remote)
        # The transient user has no login home in passwd. Name the persistent
        # known_hosts file explicitly and ask in this same PTY on first use.
        opts = [
            "-F",
            "none",
            "-o",
            "ForwardAgent=no",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "StrictHostKeyChecking=ask",
            "-o",
            "UserKnownHostsFile=" + home + "/known_hosts",
            "-o",
            "ServerAliveInterval=15",
        ]
        if sftp:
            return args + ["/usr/bin/sftp"] + opts + ["-P", port, "--", host]
        return args + ["/usr/bin/ssh"] + opts + ["-p", port, "-t", "--", host]
    return args + [
        "--setenv=HISTFILE=/dev/null",
        "--setenv=PS1=go:\\w$ ",
        "/bin/bash",
        "--noprofile",
        "--norc",
        "-i",
    ]


class Console:
    def __init__(self, remote="", sftp=False):
        import pty, fcntl, termios, struct, secrets

        self.unit = "minicpm-go-shell-" + secrets.token_hex(6)
        args = command(self.unit, remote, sftp)
        self.remote = remote
        self.sftp = sftp
        self.buf = ""
        self.decode = codecs.getincrementaldecoder("utf8")("replace")
        self.fd, child = pty.openpty()
        try:
            fcntl.ioctl(child, termios.TIOCSWINSZ, struct.pack("HHHH", 12, 54, 0, 0))
            os.set_blocking(self.fd, False)
            self.proc = subprocess.Popen(
                args,
                stdin=child,
                stdout=child,
                stderr=child,
                close_fds=True,
                start_new_session=True,
                env={"PATH": "/usr/bin:/bin", "TERM": "dumb", "LANG": "C.UTF-8"},
            )
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(child)
        self.since = time.monotonic()

    def drain(self):
        if self.fd is None:
            return False
        changed = False
        for _ in range(8):
            try:
                data = os.read(self.fd, 4096)
            except (BlockingIOError, OSError):
                break
            if not data:
                break
            self.buf = (self.buf + self.decode.decode(data))[-16000:]
            changed = True
        if self.proc.poll() is not None:
            self.buf += "\n[会话结束，退出码 %s]" % self.proc.returncode
            os.close(self.fd)
            self.fd = None
            changed = True
        return changed

    def lines(self):
        text = CSI.sub("", self.buf).replace("\r\n", "\n")
        result = []
        for line in text.split("\n")[-180:]:
            line = line.split("\r")[-1]
            if "\b" in line:
                row = []
                for c in line:
                    if c == "\b":
                        if row:
                            row.pop()
                    else:
                        row.append(c)
                line = "".join(row)
            line = "".join(c for c in line.expandtabs(4) if c.isprintable())
            result.extend(line[i : i + 54] for i in range(0, max(1, len(line)), 54))
        return result

    def write(self, text):
        if self.fd is None or self.proc.poll() is not None:
            raise ValueError("会话已经结束")
        data = text.encode()
        if len(data) > 1024:
            raise ValueError("单次输入请限制在 1024 字节内")
        if os.write(self.fd, data) != len(data):
            raise ValueError("终端繁忙，输入可能不完整")

    def close(self):
        self.buf = ""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.proc.poll() is None:
            try:
                subprocess.run(
                    ["/usr/bin/systemctl", "--quiet", "--no-block", "stop", self.unit + ".service"],
                    timeout=2,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.proc.wait(1)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
                try:
                    self.proc.wait(1)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(1)
