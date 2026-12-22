"""Opt-in VoxCPM2 → real O5 FC → local agent queue interception.

Run on the board with python3 -IBu tests/qa_voice.py --paid
and optionally pass --app /absolute/path/to/a/flat/test/app.
No live media. By default no user session, database or real tool execution.
--execute permits only the exact synthetic calculation in the active test session.
"""

import argparse
import asyncio
import base64
import io
import json
import re
from pathlib import Path
import signal
import sys
import time
import urllib.request
import wave
from unittest.mock import patch


PROMPT = "帮我写一段 Python 程序，用终端运行，计算一到十的平方和，告诉我结果。"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def audio_data(response):
    """MAP's wav response format describes the decoded payload of an SSE stream."""
    limit = 3 << 20
    budget = 2 * limit
    first = response.read(4)
    if first == b"RIFF":
        body = first + response.read(limit)
        if len(body) > limit:
            raise ValueError
        return body
    data = bytearray()
    chunks = 0
    while budget > 0:
        line = first + response.readline(budget + 1)
        first = b""
        budget -= len(line)
        if not line or budget < 0:
            raise ValueError
        if not line.startswith(b"data:"):
            continue
        item = json.loads(line[5:])
        kind = item.get("type")
        if kind == "speech.audio.done":
            if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
                raise ValueError
            print("VoxCPM2 SSE chunks", chunks, "decoded bytes", len(data))
            return bytes(data)
        if kind == "speech.audio.delta":
            data.extend(base64.b64decode(item.get("audio") or item["delta"], validate=True))
            chunks += 1
            if len(data) > limit:
                raise ValueError
        elif kind == "error":
            raise ValueError
    raise ValueError


def speech(data):
    import numpy as np

    key = (data / "map.key").read_text(encoding="utf-8-sig").strip()
    req = urllib.request.Request(
        "https://api.modelbest.cn/v1/audio/speech",
        data=json.dumps(
            dict(model="VoxCPM2", input=PROMPT, response_format="wav"), ensure_ascii=False
        ).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with client.open(req, timeout=11) as response:
        print("VoxCPM2 HTTP", response.status)
        body = audio_data(response)
    with wave.open(io.BytesIO(body)) as wav:
        assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
        rate = wav.getframerate()
        pcm = np.frombuffer(wav.readframes(16 * rate), "<i2")
    assert rate > 0 and rate < len(pcm) < 16 * rate
    data = np.interp(np.arange(0, len(pcm), rate / 16000), np.arange(len(pcm)), pcm)
    print("synthetic VoxCPM2", rate, "Hz", round(len(data) / 16000, 2), "seconds")
    return bytes(6400) + data.astype("<i2").tobytes()


async def probe(harness, live, wire, raw, execute=False):
    jobs = []
    sid = "3" if execute else "51"
    local = harness.request
    finished = []
    if execute:
        assert str(harness.call("timeline")["session"]["id"]) == sid
        assert not any(harness.DATA.glob("*-shared-3.json"))
        assert harness.execution_mode(sid) == "full"
    accepted = asyncio.Event()

    def service(route, **body):
        if route == "timeline":
            if execute:
                assert str(local(route, {})["session"]["id"]) == sid
            return {"session": {"id": sid}}
        assert body.get("_sid") == sid
        if route == "record":
            return {}
        if route == "agent" and body.get("op") == "local":
            text = body["text"]
            assert not jobs and text.startswith("agent-goal ")
            if execute:
                simplify = (
                    lambda s: re.sub(r"[，。,.\s]", "", s).casefold().replace("一到十", "1到10")
                )
                assert simplify(text) == simplify("agent-goal " + PROMPT)
                res = local(route, body)
                print("native job", res["id"])
                jobs.append(text)
                return res
            jobs.append(text)
            print("intercepted", repr(text[:240]))
            return {"id": "1", "state": "queued"}
        if route == "tasks" and body.get("op") == "get" and jobs:
            if execute:
                row = local(route, body)
                if row["state"] == "done":
                    out = row["output"]
                    assert (
                        "bash → " in out
                        and '"exit_code":0' in out
                        and "385" in out.split("bash → ")[-1]
                    )
                    finished.append(True)
                    print("verified terminal exit 0 and 385")
                return row
            return dict(sid=sid, id="1", verify="4", text=jobs[0], state="queued")
        raise AssertionError("unexpected route")

    def blocked(*args, **kwargs):
        return {"error": "合成测试仅接收整句代码任务，请用 go_agent，不执行其他操作"}

    class Synthetic:
        offset = 0

        async def sample(self, owner):
            parts = []
            for _ in range(10):
                await asyncio.sleep(0.1)
                chunk = raw[self.offset : self.offset + 3200].ljust(3200, b"\0")
                self.offset += 3200
                owner.heard(chunk)
                parts.append(chunk)
            return live.encode_pcm(b"".join(parts)), None

        async def play(self, pcm):
            pass

    class Trace:
        async def send(self, packet):
            item = json.loads(packet)
            if item["type"] == "input.tool_result":
                body = json.loads(item["content"])
                print("receipt", body.get("state"), body.get("source"), body.get("error"))
                if jobs and not execute and body.get("state") == "queued":
                    accepted.set()
            await ws.send(packet)
            if (
                execute
                and finished
                and item.get("type") == "input.standalone_event"
                and item.get("event_id", "").startswith("agent_")
            ):
                assert "385" in item["content"] and "bash →" not in item["content"]
                accepted.set()

        async def recv(self):
            packet = await ws.recv()
            item = json.loads(packet)
            if item["type"] == "response.tool_call.done":
                name, args = wire.parse_tool(item)
                print("FC", name, repr(str(args.get("utterance", ""))[:225]))
            if wire.input_transcript(item):
                print("final input transcript event")
            return packet

    with (
        patch.object(harness, "call", service),
        patch.object(live, "call", service),
        patch.object(harness, "request", blocked),
        patch.object(harness.Harness, "invoke", blocked),
        patch.object(harness, "execution_mode", return_value="full"),
    ):
        actor = harness.Harness(sid, foreground=True)
        controller = live.Live()
        async with wire.connect() as ws:
            await wire.handshake(
                ws, [*harness.SCHEMA.values(), *wire.foreground_tools()], context=""
            )
            print("O5 ready, synthetic PCM only")
            speak = asyncio.create_task(controller.converse(Trace(), actor, Synthetic()))
            wait = asyncio.create_task(accepted.wait())
            try:
                done, _ = await asyncio.wait([speak, wait], return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in (speak, wait):
                    task.cancel()
                await asyncio.gather(speak, wait, return_exceptions=True)
                await ws.send('{"type":"session.close"}')
    assert len(jobs) == 1 and accepted.is_set()
    text = jobs[0].casefold()
    assert (
        ("程序" in text or "代码" in text or "python" in text) and "终端" in text and "平方" in text
    )
    assert any(num in text for num in ("10", "十"))
    print(
        "PASS O5 → one native task → terminal → answer summary sent to O5"
        if execute
        else "PASS real FC to one intercepted agent request. No command executed."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--paid", action="store_true", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--app", type=Path, default=Path("/maixapp/apps/minicpm_go"))
    args = parser.parse_args()
    if not __debug__ or not args.app.is_absolute():
        raise SystemExit(2)
    signal.alarm(35)
    start = time.monotonic()
    app = args.app.resolve()
    sys.path.insert(0, str(app))
    import harness, live, protocol

    assert all(Path(m.__file__).resolve().parent == app for m in (live, harness, protocol))
    assert hasattr(harness, "VoiceAgent") and hasattr(protocol, "foreground_tools")
    raw = speech(protocol.DATA)
    asyncio.run(
        asyncio.wait_for(
            probe(harness, live, protocol, raw, args.execute),
            timeout=max(1.0, 31 - time.monotonic() + start),
        )
    )
    signal.alarm(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Print only this script's function names and line numbers. Exception
        # messages, response bodies and traceback locals may contain secrets.
        locations = []
        tb = exc.__traceback__
        while tb:
            code = tb.tb_frame.f_code
            if code.co_filename == __file__:
                locations.append(f"{code.co_name}@{tb.tb_lineno}")
            tb = tb.tb_next
        status = getattr(exc, "code", None)
        print(
            "FAILED",
            type(exc).__module__,
            type(exc).__name__,
            status if type(status) is int else "-",
            " > ".join(locations),
        )
        sys.exit(1)
