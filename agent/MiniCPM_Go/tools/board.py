"""Verify the configured board fingerprint before key or password authentication."""

from contextlib import contextmanager
from getpass import getpass
import os
import sys
import socket
import hashlib
import base64
import hmac
from pathlib import Path
import paramiko

sys.path.insert(0, str(Path(__file__).resolve().parent))
from board_identity import HOST, HOST_KEY, USER, IDENTITY, require_board

ROOT = Path(__file__).resolve().parents[1]


def private_key(filename):
    path = Path(filename).expanduser()
    if hasattr(paramiko.PKey, "from_path"):
        return paramiko.PKey.from_path(path)
    # Older Paramiko versions bundled with the host Python lack PKey.from_path.
    for kind in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return kind.from_private_key_file(str(path))
        except paramiko.PasswordRequiredException:
            raise
        except (ValueError, paramiko.SSHException):
            continue
    raise ValueError("无法读取 PINEA_SSH_KEY 指定的密钥文件。")


@contextmanager
def connect(host=HOST, fingerprint=HOST_KEY):
    require_board(host, fingerprint)
    t = paramiko.Transport(socket.create_connection((host, 22), timeout=8))
    try:
        t.start_client(timeout=8)
        actual = "SHA256:" + base64.b64encode(
            hashlib.sha256(t.get_remote_server_key().asbytes()).digest()
        ).decode().rstrip("=")
        if not hmac.compare_digest(fingerprint, actual):
            raise RuntimeError("Host key mismatch, verify board identity first")
        if IDENTITY:
            t.auth_publickey(USER, private_key(IDENTITY))
        else:
            t.auth_password(USER, getpass("PineaCam SSH password: "))
        t.set_keepalive(25)
        yield t
    finally:
        t.close()


def configure_key(t):
    """Transfer only the supplied personal MAP key over the authenticated SSH channel."""
    file = os.getenv("PINEA_MAP_KEY_FILE")
    if not file:
        raise ValueError("请设置 PINEA_MAP_KEY_FILE，指向仓库外的单行 MAP 密钥文件。")
    key = Path(file).expanduser().read_text(encoding="utf-8-sig").strip()
    if not (20 < len(key) < 256 and key.isascii() and all(c.isalnum() or c in "-_." for c in key)):
        raise ValueError("Expected one plain MAP API key")
    c = t.open_session()
    c.settimeout(20)
    c.exec_command("""set -eu
cd /var/lib/minicpm-go
test -f .minicpm-go
umask 077
temp=$(mktemp ./map-new.XXXXXX)
trap 'rm -f -- "$temp"' EXIT
cat > "$temp"
test -s "$temp"
chown minicpm-go:minicpm-go "$temp"
chmod 600 "$temp"
mv -T "$temp" map.key
systemctl restart minicpm-go
""")
    c.sendall(key.encode())
    c.shutdown_write()
    if c.recv_exit_status() != 0:
        raise RuntimeError("Personal MAP key setup failed")
    c.close()
