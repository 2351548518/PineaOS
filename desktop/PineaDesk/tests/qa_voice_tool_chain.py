"""Paid voice-to-tool smoke test. No personal audio, history, media or actual tools."""

import os, asyncio, resource, time, sys, signal, json
from pathlib import Path
from unittest.mock import patch
import tempfile
from contextlib import suppress

assert __debug__ and sys.argv[1:] == ["--synthetic-map"] and os.getuid() != 0
assert Path.cwd() == Path("/var/lib/minicpm-go")
signal.alarm(66)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    "/opt/pineacam/minicpm-go/app",
    "/maixapp/apps/minicpm_go",
]
import ambient_voice, harness, live, protocol
from test_execution import Workspace
import numpy as np


class Source:
    def __init__(self, raw):
        self.raw = raw
        self.n = self.out = 0
        self.t0 = time.monotonic()

    async def sample(self, owner):
        i = self.n * 32000
        data = self.raw[i : i + 32000].ljust(32000, b"\x00")
        for j in range(10):
            await asyncio.sleep(max(0, self.t0 + self.n + (j + 1) * 0.1 - time.monotonic()))
            owner.heard(data[3200 * j : 3200 * j + 3200])
        self.n += 1
        return live.encode_pcm(data), None

    async def play(self, pcm):
        self.out += len(pcm)


async def main():
    rate, pcm = ambient_voice.synthesize(4, "请帮我打开相机，拍一张照片之后打开相册查看照片。")
    data = np.frombuffer(pcm, "<i2")
    buf = (
        bytes(6400)
        + np.interp(np.arange(0, len(data), rate / 16000), np.arange(len(data)), data)
        .astype("<i2")
        .tobytes()
    )
    print("test input ms", len(buf) // 32)
    wsdata = Workspace()

    def no_real_call(route, **body):
        if route == "timeline":
            return {"session": {"id": "5"}}
        return wsdata.call(route, **body)

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(harness, "DATA", Path(tmp)),
        patch.object(harness, "request", wsdata.request),
        patch.object(harness, "call", no_real_call),
        patch.object(live, "call", no_real_call),
    ):
        h = harness.Harness("5", foreground=True)
        ui = live.Live()
        async with protocol.connect() as ws:
            await protocol.handshake(ws, list(harness.SCHEMA.values()))
            src = Source(buf)

            class Trace:
                send = ws.send

                async def recv(self):
                    data = await ws.recv()
                    event = json.loads(data)
                    if event["type"] == "response.tool_call.done":
                        try:
                            name, args = protocol.parse_tool(event)
                        except (KeyError, ValueError):
                            print("invalid FC", str(event.get("error"))[:100], src.n)
                            return data
                        print(
                            "tool",
                            name if name in harness.SCHEMA else "unknown",
                            "utterance",
                            args.get("utterance", "")[:62],
                            "plan",
                            str(args.get("plan"))[:80],
                        )
                    return data

            try:
                with suppress(TimeoutError):
                    await asyncio.wait_for(ui.converse(Trace(), h, src), 12)
            finally:
                with suppress(Exception):
                    await ws.send('{"type":"session.close"}')
        action = ui.take_handoff()
        print(
            "synthetic units",
            src.n,
            "mock approvals",
            len(wsdata.approvals),
            "result",
            action[4:] if action else None,
            "audio output bytes discarded",
            src.out,
        )
        assert (
            action
            and len(action) == 6
            and action[4] == ["camera", "snap", "photos", "view"]
            and ui.take_handoff() is None
        )


try:
    asyncio.run(main())
except Exception as error:
    import traceback

    print(
        "failed",
        type(error).__name__,
        [
            (Path(fr.filename).name, fr.lineno)
            for fr in traceback.extract_tb(error.__traceback__)[-4:]
        ],
    )
    sys.exit(1)
