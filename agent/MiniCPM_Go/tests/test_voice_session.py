"""Offline session-race checks. No connections to hardware, MAP or local services."""

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import agent_context
import background
import harness
import live
import protocol

ID = "52"


def state(sid=ID):
    return {"key": "yes", "session": {"id": sid}, "events": [], "jobs": []}


def test_monitor_tolerates_full_old_timeline_and_does_not_pin_probe():
    with patch.object(live, "call", return_value=state()) as call:
        asyncio.run(live.check_session(ID))
        call.assert_called_once_with("timeline", op="probe")


@pytest.mark.parametrize("bad", [state("88"), dict(state(), key="no"), {}, TimeoutError("private")])
def test_probe_stops_when_identity_or_key_invalid(bad):
    with patch.object(live, "call", side_effect=[bad]):
        with pytest.raises(live.SessionError) as failure:
            asyncio.run(live.check_session(ID))
        assert "private" not in str(failure.value)


def test_read_does_not_block_media_loop():
    async def run():
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def slow(*args, **kwargs):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(1), "loop blocked by local call"
            return state()

        with patch.object(live, "call", side_effect=slow):
            probe = asyncio.create_task(live.check_session(ID))
            try:
                await asyncio.wait_for(entered.wait(), 0.7)
                assert not probe.done()
            finally:
                release.set()
            await probe

    asyncio.run(run())


class WebSocket:
    def __init__(self, *types):
        self.events = list(types)
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def recv(self):
        return json.dumps({"type": self.events.pop(0)})

    async def send(self, payload):
        self.sent.append(json.loads(payload)["type"])


@pytest.mark.parametrize(
    "checkpoints,expected",
    [
        (["88"], []),
        ([ID, "88"], []),
        ([ID, ID, "88"], ["session.init"]),
    ],
)
def test_no_microphone_if_session_changed_during_launch_or_queue(checkpoints, expected):
    ws = WebSocket("session.queue_done", "session.created")
    media = SimpleNamespace(open=AsyncMock(), close=AsyncMock())
    engine = live.Live()
    engine.expected_sid = ID
    with (
        patch.object(live, "call", side_effect=[state(sid) for sid in checkpoints]),
        patch.object(live, "DeviceMedia", return_value=media),
        patch.object(protocol, "connect", return_value=ws) as connect,
        patch.object(protocol, "init_packet", return_value={"type": "session.init"}),
        patch.object(agent_context, "context", return_value=""),
    ):
        with pytest.raises(live.SessionError):
            asyncio.run(engine._run())
        assert connect.call_count == (len(checkpoints) > 1)
        assert ws.sent == expected
        media.open.assert_not_awaited()


def test_duplicate_queue_done_cannot_resend_session():
    ws = WebSocket("session.queue_done", "session.queue_done", "session.created")
    check = AsyncMock()
    with patch.object(protocol, "init_packet", return_value={"type": "session.init"}):
        asyncio.run(protocol.handshake(ws, [], before_init=check))
    assert ws.sent == ["session.init"]
    check.assert_awaited_once()


def test_running_call_releases_mic_when_probe_detects_switch():
    async def run():
        ws = WebSocket("session.queue_done", "session.created")
        original = ws.recv

        async def receive():
            return await original() if ws.events else await asyncio.Event().wait()

        ws.recv = receive
        media = SimpleNamespace(open=AsyncMock(), close=AsyncMock(), sample=AsyncMock())

        # The fake microphone blocks in capture. The identity monitor must still
        # run independently of the number of audio packets sent.
        async def sample(owner):
            await asyncio.Event().wait()

        media.sample.side_effect = sample
        engine = live.Live()
        engine.expected_sid = ID
        real_sleep = asyncio.sleep

        async def advance(seconds):
            assert seconds == 2
            await real_sleep(0)

        with (
            patch.object(live, "call", side_effect=[state(), state(), state(), state("88")]),
            patch.object(live, "DeviceMedia", return_value=media),
            patch.object(protocol, "connect", return_value=ws),
            patch.object(protocol, "init_packet", return_value={"type": "session.init"}),
            patch.object(asyncio, "sleep", side_effect=advance),
            patch.object(agent_context, "context", return_value=""),
        ):
            with pytest.raises(live.SessionError):
                await asyncio.wait_for(engine._run(), 1)
            assert ws.sent == ["session.init", "session.close"]
            media.open.assert_awaited_once()
            media.close.assert_awaited_once()

    asyncio.run(run())


def test_unsolicited_session_does_not_open_mic():
    with pytest.raises(RuntimeError):
        asyncio.run(protocol.handshake(WebSocket("session.created"), []))


def test_background_authorization_keeps_original_sid():
    async def run():
        loop = asyncio.get_running_loop()
        with (
            patch.object(loop, "add_signal_handler"),
            patch.object(live, "call", return_value=state("88")),
            patch.object(harness, "call") as record,
            patch.object(protocol, "connect") as connect,
        ):
            await background.talk(ID)
            connect.assert_not_called()
            assert record.call_args.kwargs["_sid"] == ID
            assert "切换会话" in record.call_args.kwargs["text"]

    asyncio.run(run())


def test_valid_launch_forwards_sid_but_rejects_malformed_selector():
    with (
        patch.object(background, "remaining", side_effect=[0, 15, 0]),
        patch.object(background, "launch") as launch,
    ):
        background.start_talk(ID)
        assert launch.call_args.args[1][-2:] == ["supervise", ID]
        with pytest.raises(ValueError):
            background.start_talk("abc")
        launch.assert_called_once()


def test_stale_background_lease_does_not_block_new_session(tmp_path):
    proc = tmp_path / "42"
    proc.mkdir()
    stat = proc / "stat"
    record = tmp_path / "talk.json"
    valid = {"start": "12", "pid": 42, "until": 278.5}

    def process(status):
        stat.write_bytes(b"42 (name) extra) " + status + b" 0" * 18 + b" 12")

    with (
        patch.object(background, "PROC", tmp_path),
        patch.object(background, "TALK", record),
        patch.object(background.time, "monotonic", return_value=100),
    ):
        process(b"S")
        record.write_text(json.dumps(valid))
        assert background.remaining() == 179
        for status in (b"Z", b"X"):
            process(status)
            assert background.remaining() == 0
        process(b"S")
        for value in (
            None,
            [],
            14,
            dict(valid, pid=True),
            dict(valid, start="1"),
            dict(valid, until=99),
            dict(valid, until=281),
            dict(valid, until=float("inf")),
            dict(valid, until=float("nan")),
        ):
            record.write_text(json.dumps(value))
            assert background.remaining() == 0
        record.write_bytes(b" " * 513 + json.dumps(valid).encode())
        assert background.remaining() == 0
