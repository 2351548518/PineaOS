"""Offline checks. No key, photo, real helper, model calls or board data."""

import errno
import http.client
import socket
import sqlite3
import ssl
import urllib.error
from unittest.mock import patch

import pytest

import team_worker
import worker


@pytest.mark.parametrize(
    "cause,expected",
    [
        (socket.gaierror("secret"), "DNS"),
        (ssl.SSLCertVerificationError("secret"), "证书"),
        (ssl.SSLError("secret"), "安全连接"),
        (OSError(errno.EHOSTUNREACH, "secret"), "网关"),
        (OSError(errno.ENETUNREACH, "secret"), "网关"),
        (ConnectionRefusedError("secret"), "拒绝"),
        (ConnectionResetError("secret"), "中断"),
        (TimeoutError("secret"), "发送超时"),
        ("secret", "连接异常"),
    ],
)
def test_urllib_cause_is_safe(cause, expected):
    with patch.object(team_worker, "_check_network") as probe:
        msg = team_worker._failure(urllib.error.URLError(cause))
    probe.assert_called_once_with()
    assert expected in msg and "secret" not in msg


@pytest.mark.parametrize(
    "code,expected",
    [(401, "Key"), (402, "额度"), (403, "权限"), (429, "请求过多"), (503, "服务暂时不可用")],
)
def test_http_received(code, expected):
    err = urllib.error.HTTPError("secret", code, "secret", {}, None)
    with patch.object(team_worker, "_check_network") as probe:
        msg = team_worker._failure(err)
    assert probe.call_count == int(code >= 500)
    assert str(code) in msg and expected in msg and "secret" not in msg


def test_no_probe_on_local_task_timeout_or_file_error():
    with patch.object(team_worker, "_check_network") as probe:
        assert "到时" in team_worker._failure(TimeoutError())
        assert "secret" not in team_worker._failure(FileNotFoundError("secret"))
    probe.assert_not_called()


def test_busy_probe_does_not_mask_error():
    with (
        patch.object(team_worker.socket, "AF_UNIX", 1, create=True),
        patch.object(team_worker.socket, "socket") as sock,
    ):
        endpoint = sock.return_value.__enter__.return_value
        endpoint.sendto.side_effect = BlockingIOError("busy")
        assert "DNS" in team_worker.map_failure(socket.gaierror("secret"))
        endpoint.setblocking.assert_called_once_with(False)
        endpoint.sendto.assert_called_once_with(b"check", "/run/pinea-network/check.sock")


@pytest.mark.parametrize(
    "failure,expected",
    [
        (TimeoutError("secret"), "等待回复超时"),
        (http.client.IncompleteRead(b"secret"), "连接中断"),
        (urllib.error.URLError(socket.gaierror("secret")), "DNS"),
        (urllib.error.HTTPError("secret", 401, "secret", {}, None), "Key"),
    ],
)
def test_worker_stops_without_replaying_job(failure, expected):
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,model TEXT,state TEXT,
                          due INT,period INT,output TEXT DEFAULT '',ts INT,verify INT DEFAULT 0);
        CREATE TABLE events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT);
        INSERT INTO jobs VALUES (88,2,'chat','demo','MiniCPM-OCR-1.0','running',0,0,'',10,0);
    """)
    with (
        patch.object(worker.sqlite3, "connect", return_value=db),
        patch.object(worker, "Path"),
        patch.object(worker, "request_body", return_value={"image": "dummy"}),
        patch.object(worker, "send", side_effect=failure) as send,
        patch.object(team_worker, "_check_network"),
    ):
        worker.execute(88)
    state, msg = db.execute("SELECT state,output FROM jobs WHERE id=88").fetchone()
    assert state == "failed" and expected in msg and "secret" not in msg
    assert send.call_count == 1
    db.close()
