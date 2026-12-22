"""Probe the shipping Live.converse entry with no device or application access.

    python3 -IBu tests/synthetic_entry.py [--app /absolute/flat/app]

Default is offline, using artificial PCM and replayed protocol frames.
--paid opts into one VoxCPM2 synthesis and one O5 session, reusing the
fixed test phrase and decoder from qa_voice.py next to this script.
There is no execution mode. Every submission and UI handoff is intercepted.
"""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sys
from unittest.mock import patch

SID = "64"
GOAL = "请写一段程序，用终端运行并告诉我结果"
STOCK = "d9debf2df66bc08e9813ab0f9defc36be9c1cfc3fa2038db8700c57556a3ba85"


def reject(*args, **kwargs):
    raise AssertionError("unexpected external action")


def guard(paid):
    def audit(event, args):
        if event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"):
            reject()
        if event == "socket.connect":
            address = args[1]
            if not paid or not isinstance(address, tuple) or address[1] != 443:
                reject()
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = os.fsdecode(args[0])
            if path.startswith(("/dev/snd", "/dev/video", "/dev/input", "/var/lib/minicpm-go")):
                if not (paid and path == "/var/lib/minicpm-go/map.key" and args[1] == "r"):
                    reject()

    sys.addaudithook(audit)


class Media:
    def __init__(self, raw):
        self.raw = raw
        self.offset = 0

    async def sample(self, controller):
        if self.raw is None:
            if self.offset:
                await asyncio.sleep(10)
            self.offset = 1
            chunk = b"\x00\x10\x00\xf0" * 800
            controller.heard(chunk)
            controller.heard(chunk)
            await asyncio.sleep(0.36)
            return live.encode_pcm((chunk * 2).ljust(32000, b"\0")), None
        parts = []
        for _ in range(10):
            await asyncio.sleep(0.1)
            part = self.raw[self.offset : self.offset + 3200].ljust(3200, b"\0")
            controller.heard(part)
            self.offset += 3200
            parts.append(part)
        return live.encode_pcm(b"".join(parts)), None

    async def play(self, pcm):
        pass  # Deliberately discard all decoded samples.


class Intercept:
    def __init__(self, ws=None, events=()):
        self.ws, self.events = ws, list(events)
        self.ready = asyncio.Event()
        self.jobs, self.results, self.names = [], [], []
        self.frames = self.asr = self.records = 0

    def service(self, route, **body):
        if route == "timeline" and body == {"op": "probe"}:
            return dict(session={"id": SID}, key="yes")
        assert body.get("_sid") == SID
        if route == "record":
            self.records += 1
            return {}
        if route == "agent" and body.get("op") == "local":
            assert re.fullmatch("[0-9a-f]{32}", body["request_id"])
            assert not self.jobs and body["text"].startswith("agent-goal ")
            self.jobs.append(body["text"][11:])
            return {"id": "1", "state": "queued"}
        if route == "tasks" and body.get("op") == "get" and body.get("id") == "1" and self.jobs:
            return dict(
                id="1", sid=SID, state="queued", verify="4", text="agent-goal " + self.jobs[0]
            )
        reject()

    async def send(self, packet):
        item = json.loads(packet)
        if item["type"] == "input.append":
            assert "video_frames" not in item["input"]
            self.frames += 1
            self.ready.set()
        elif item["type"] == "input.tool_result":
            self.results.append(json.loads(item["content"]))
        else:
            reject()
        if self.ws:
            await self.ws.send(packet)

    async def recv(self):
        await self.ready.wait()
        if self.ws and not self.jobs:
            item = json.loads(await self.ws.recv())
        else:
            item = self.events.pop(0) if self.events else {"type": "session.closed"}
        if wire.input_transcript(item) is not None:
            self.asr += 1
        if item.get("type") == "response.tool_call.done":
            name = item.get("call", {}).get("name")
            self.names.append(name if name in wire.FRONT_TOOLS else "unlisted")
        return json.dumps(item)

    async def run(self, raw=None):
        controller = live.Live()
        with (
            patch.object(harness, "call", self.service),
            patch.object(live, "call", self.service),
            patch.object(harness, "request", reject),
            patch.object(harness, "HTTPConnection", reject),
            patch.object(harness.Harness, "invoke", return_value={"error": "离线探针不操作设备"}),
            patch.object(harness, "execution_mode", return_value="full"),
            patch.object(live, "execution_mode", return_value="full"),
            patch.object(live, "DeviceMedia", reject),
        ):
            actor = harness.Harness(SID, foreground=True)
            await controller.converse(self, actor, Media(raw))
        handoff = controller.take_handoff()
        assert controller.take_handoff() is None
        if handoff:
            assert handoff[:3] == (SID, None, None) and not self.jobs
        result = self.results[-1] if self.results else {}
        state = result.get("state") or ("rejected" if "error" in result else "dialog")
        print(
            "frames",
            self.frames,
            "final_asr",
            self.asr,
            "fc",
            self.names[:8],
            "receipt",
            state,
            "intercepted",
            len(self.jobs),
            "handoff",
            handoff[4] if handoff else "-",
        )
        return state, handoff


async def offline():
    tools = [*harness.SCHEMA.values(), *wire.foreground_tools()]
    schema = wire.init_packet(tools, wav=b"offline")["payload"]["system"]["tools"]
    names = {row["function"]["name"] for row in schema}
    assert names == set(wire.FRONT_TOOLS) and names.isdisjoint({"go_sequence", "go_apps"})
    for name, text, match, expect in [
        ("go_heard", "我想学习写代码", True, "dialog"),
        ("go_agent", GOAL, True, "queued"),
        ("go_agent", GOAL, None, "review"),
        ("go_agent", GOAL, False, "review"),
        ("go_agent", "不要执行代码", True, "rejected"),
        ("go_sequence", "调节亮度", True, "rejected"),
    ]:
        events = []
        if match is not None:
            events.append(
                dict(
                    type="input_audio_transcription.completed",
                    transcript=text,
                    input_id="unit_000000" if match else "unit_999999",
                )
            )
        events.append(
            dict(
                type="response.tool_call.done",
                tool_call_id="synthetic",
                call=dict(name=name, arguments={"utterance": text}),
            )
        )
        test = Intercept(events=events)
        state, item = await test.run()
        assert state == expect and test.results
        assert test.jobs == ([text] if expect == "queued" else [])
        if expect == "review":
            assert item[4:] == ("agent", (text, "full", True, False))
        else:
            assert item is None
        if expect == "dialog":
            assert test.records == 1
    print("PASS offline. Synthetic protocol frames, no real tool or session.")


async def paid():
    import qa_voice

    assert Path(qa_voice.__file__).resolve().parent == Path(__file__).resolve().parent
    assert hashlib.sha256(wire.REFERENCE.read_bytes()).hexdigest() == STOCK
    raw = qa_voice.speech(wire.DATA)
    async with wire.connect() as ws:
        await wire.handshake(ws, [*harness.SCHEMA.values(), *wire.foreground_tools()], context="")
        probe = Intercept(ws)
        try:
            state, item = await probe.run(raw)
        finally:
            await ws.send('{"type":"session.close"}')
    assert "go_agent" in probe.names and state in ("review", "queued")
    if state == "review":
        assert item[4] == "agent" and item[5][2] is True
        text = item[5][0]
    else:
        assert probe.asr and len(probe.jobs) == 1
        text = probe.jobs[0]
    normalized = re.sub(r"\W", "", text.casefold()).replace("一到十", "1到10")
    assert "程序" in normalized or "代码" in normalized or "python" in normalized
    assert (
        "终端" in normalized
        and "平方和" in normalized
        and ("10" in normalized or "十" in normalized)
    )
    print("PASS synthetic O5 goal intercepted. No task, device, or workspace access.")


async def check(with_map):
    guard(with_map)
    await asyncio.wait_for(offline(), 9)
    if with_map:
        await asyncio.wait_for(paid(), 30)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app", type=Path, default=Path("/maixapp/apps/minicpm_go"))
    cli.add_argument("--paid", action="store_true")
    args = cli.parse_args()
    if not __debug__ or not args.app.is_absolute() or args.paid and not sys.flags.isolated:
        raise SystemExit(2)
    try:
        app = args.app.resolve(strict=True)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        sys.path[:0] = [str(app / p) for p in ("", "runtime", "runtime/tools", "voice")]
        import harness, live, protocol as wire

        assert all(Path(m.__file__).resolve().is_relative_to(app) for m in (live, harness, wire))
        print(
            "extensions", [m.__name__ for m in (harness, live, wire) if m.__file__.endswith(".so")]
        )
        if hasattr(signal, "alarm"):
            signal.alarm(42)
        asyncio.run(check(args.paid))
        if hasattr(signal, "alarm"):
            signal.alarm(0)
    except Exception as exc:
        tb = exc.__traceback__
        lines = []
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                lines.append(tb.tb_lineno)
            tb = tb.tb_next
        print("FAILED", type(exc).__name__, lines)
        sys.exit(1)
