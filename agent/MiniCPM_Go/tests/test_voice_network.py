"""Offline foreground + companion transport failures. No audio, keys or external traffic."""

import asyncio
import socket
import ssl
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

import ambient_voice as pet
import background
import harness
import live


def test_adhoc_network_hint_is_bounded_and_nonblocking(tmp_path):
    report = tmp_path / "status"
    with (
        patch.object(live, "NETWORK", tmp_path),
        patch.object(live.time, "time", return_value=650),
        patch.object(live.socket, "socket") as sock,
        patch.object(live.socket, "AF_UNIX", 1, create=True),
    ):
        report.write_bytes(b"state=gateway\nupdated=560\n")
        probe = sock.return_value.__enter__.return_value
        probe.sendto.side_effect = lambda *_: report.write_bytes(b"state=checking\nupdated=650\n")
        assert "网关" in live.voice_failure(TimeoutError(), "connect")
        probe.setblocking.assert_called_once_with(False)
        probe.sendto.assert_called_once_with(b"check", str(tmp_path / "check.sock"))
        probe.sendto.side_effect = BlockingIOError()
        for data in (
            b"state=gateway\nupdated=559\n",
            b"state=gateway\nupdated=651\n",
            b"state=gateway\nupdated=nan\n",
            b"x" * 4097 + b"\nstate=gateway\nupdated=649\n",
            b"\xff",
            b"state=untrusted\nupdated=650\n",
            b"state=online\nupdated=650\n",
        ):
            report.write_bytes(data)
            assert "超时" in live.voice_failure(TimeoutError(), "connect")
        report.unlink()
        assert "DNS" in live.voice_failure(socket.gaierror(), "connect")


@pytest.mark.parametrize(
    "state,expected",
    [
        ("no_wifi", "Wi-Fi"),
        ("no_ip", "地址"),
        ("no_route", "路由"),
        ("gateway", "网关"),
        ("dns", "DNS"),
        ("tcp", "MAP"),
        ("tls", "安全连接"),
    ],
)
def test_connect_hints(tmp_path, state, expected):
    (tmp_path / "status").write_text(f"state={state}\nupdated=10\n", encoding="ascii")
    with (
        patch.object(live, "NETWORK", tmp_path),
        patch.object(live.time, "time", return_value=11),
        patch.object(live.socket, "socket", side_effect=OSError()),
    ):
        assert expected in live.voice_failure(ConnectionRefusedError(), "connect")
        if state in ("tls", "tcp"):
            assert "DNS" in live.voice_failure(socket.gaierror(), "connect")


@pytest.mark.parametrize(
    "status,expected,code",
    [
        (401, "鉴权", "voice_auth"),
        (402, "额度", "voice_quota"),
        (403, "权限", "voice_auth"),
        (429, "受限", "voice_limit"),
        (503, "503", "service_error"),
    ],
)
def test_remote_rejection_wins_even_with_bad_wifi_status(status, expected, code):
    failure = ConnectionError("do not echo")
    failure.response = SimpleNamespace(status_code=status)
    with patch.object(live, "network_hint", side_effect=AssertionError()):
        text = live.voice_failure(failure, "connect")
    assert expected in text and "echo" not in text
    assert pet.failure_code(failure, "connect") == code


def test_connect_timeout_does_not_open_or_replay_media():
    with (
        patch.object(live, "resources", nullcontext),
        patch.object(live, "Harness"),
        patch.object(live, "call", return_value={"session": {"id": "1"}, "key": "yes"}),
        patch.object(live, "DeviceMedia") as device,
        patch.object(live.wire, "connect", side_effect=TimeoutError()) as connect,
        patch.object(asyncio, "sleep", new_callable=AsyncMock) as delay,
        patch.object(live, "network_hint", return_value="热点网关不可达"),
    ):
        engine = live.Live()
        engine._thread()
        assert not engine.active
        assert engine.error == "热点网关不可达"
        assert connect.call_count == 2
        delay.assert_awaited_once_with(2)
        device.return_value.open.assert_not_called()


def test_handshake_timeout_is_not_a_network_or_media_open_error():
    with patch.object(live, "network_hint", side_effect=AssertionError()):
        assert "语音模型" in live.voice_failure(TimeoutError(), "session")
        assert "设备" in live.voice_failure(TimeoutError(), "media")
        assert "回复" in live.voice_failure(TimeoutError(), "talk")
        assert "证书" in live.voice_failure(ssl.SSLCertVerificationError(), "connect")
        assert "Key" in live.voice_failure(FileNotFoundError(), "connect")
    assert pet.failure_code(TimeoutError(), "session") == "voice_queue"
    assert pet.failure_code(TimeoutError(), "media") == "voice_device"
    assert pet.failure_code(TimeoutError(), "stream") == "voice_stalled"
    assert pet.failure_code(socket.gaierror(), "connect") == "voice_dns"
    assert pet.failure_code(ssl.SSLCertVerificationError(), "connect") == "voice_cert"


def test_tts_not_replayed_and_no_remote_text():
    with (
        patch.object(pet, "read_key", return_value="synthetic"),
        patch.object(pet.http.client, "HTTPSConnection") as client,
        patch.object(pet, "play_only") as play,
        patch.object(pet, "status"),
    ):
        conn = client.return_value
        conn.request.side_effect = TimeoutError("ignored")
        with pytest.raises(pet.VoiceFailure) as exc:
            pet.run({"mode": "say", "skin": 1, "text": "你好"})
        assert exc.value.args == ("voice_timeout",)
        play.assert_not_called()
        conn.request.assert_called_once()
        conn.close.assert_called_once()


@pytest.mark.parametrize(
    "phase,expected",
    [("connect", "热点网关不可达"), ("session", "等待语音模型超时"), ("talk", "等待语音回复超时")],
)
def test_background_timeout_includes_the_failure_stage(phase, expected):
    async def run():
        loop = asyncio.get_running_loop()
        with (
            patch.object(loop, "add_signal_handler"),
            patch.object(live, "Live") as instance,
            patch.object(live, "network_hint", return_value="热点网关不可达"),
            patch.object(harness, "call", return_value={"session": {"id": "9"}}) as service,
        ):
            instance.return_value.phase = phase
            instance.return_value._run = AsyncMock(side_effect=TimeoutError("private"))
            await background.talk()
            packet = service.call_args.kwargs
            assert packet["_sid"] == "9" and packet["role"] == "voice"
            assert expected in packet["text"] and "private" not in packet["text"]

    asyncio.run(run())


def test_background_normal_deadline_is_not_a_failure():
    async def run():
        loop = asyncio.get_running_loop()
        expires = asyncio.timeout(0)
        with (
            patch.object(loop, "add_signal_handler"),
            patch.object(live, "Live") as instance,
            patch.object(asyncio, "timeout", return_value=expires),
            patch.object(harness, "call", return_value={"session": {"id": "9"}}) as service,
        ):
            instance.return_value.phase = "talk"
            instance.return_value._run = asyncio.Event().wait
            await background.talk()
            assert expires.expired()
            assert service.call_args.kwargs["text"] == "后台语音已结束"

    asyncio.run(run())


class Dial:
    def __init__(self, error=None, upgraded=False):
        self.error = error
        self.closed = 0
        if upgraded:
            self.connection = object()

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *args):
        self.closed += 1


@pytest.mark.parametrize(
    "exc",
    [socket.gaierror(socket.EAI_AGAIN, "temporary"), ConnectionRefusedError(), TimeoutError()],
)
def test_one_transient_dial_can_recover(exc):
    async def run():
        second = Dial()
        connect = Mock(side_effect=[Dial(exc), second])
        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as delay:
            async with live.initial_socket(connect, 12) as ws:
                assert ws is second
            assert connect.call_count == 2 and second.closed == 1
            delay.assert_awaited_once_with(2)

    asyncio.run(run())


@pytest.mark.parametrize(
    "first",
    [
        Dial(ssl.SSLCertVerificationError()),
        Dial(ssl.SSLError()),
        Dial(socket.gaierror(socket.EAI_NONAME, "unknown")),
        Dial(ConnectionResetError()),
        Dial(TimeoutError(), upgraded=True),
        Dial(PermissionError()),
    ],
)
def test_permanent_or_post_tcp_failure_never_retried(first):
    async def run():
        connect = Mock(return_value=first)
        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as delay:
            with pytest.raises(type(first.error)):
                async with live.initial_socket(connect, 12):
                    pytest.fail("should not reach session setup")
            connect.assert_called_once()
            delay.assert_not_awaited()

    asyncio.run(run())


def test_response_even_with_retryable_exception_never_retried():
    async def run():
        err = TimeoutError()
        err.response = SimpleNamespace(status_code=401)
        connect = Mock(return_value=Dial(err))
        with pytest.raises(TimeoutError):
            async with live.initial_socket(connect, 12):
                pytest.fail("auth rejection")
        connect.assert_called_once()

    asyncio.run(run())


def test_session_exception_closes_only_once_without_replay():
    async def run():
        connect = Mock(return_value=Dial())
        with pytest.raises(TimeoutError):
            async with live.initial_socket(connect, 14):
                raise TimeoutError("already sent the session")
        connect.assert_called_once()
        assert connect.return_value.closed == 1

    asyncio.run(run())


def test_stop_cancels_backoff_immediately():
    async def run():
        waiting = asyncio.Event()

        async def backoff(seconds):
            waiting.set()
            await asyncio.Event().wait()

        connect = Mock(return_value=Dial(ConnectionRefusedError()))

        async def start():
            async with live.initial_socket(connect, 14):
                pytest.fail("cancelled")

        with patch.object(asyncio, "sleep", side_effect=backoff):
            task = asyncio.create_task(start())
            await asyncio.wait_for(waiting.wait(), 0.5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        connect.assert_called_once()

    asyncio.run(run())


def test_two_stalls_share_original_deadline():
    class Stall(Dial):
        async def __aenter__(self):
            await asyncio.Event().wait()

    async def run():
        connect = Mock(side_effect=[Stall(), Stall()])
        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            with pytest.raises(TimeoutError):
                async with live.initial_socket(connect, 0.18):
                    pytest.fail("second open must time out too")
        assert connect.call_count == 2

    asyncio.run(asyncio.wait_for(run(), 0.7))
