"""Transport check using only ephemeral loopback sockets, no MAP and no microphone."""

import asyncio, sys
from pathlib import Path

tests = Path(__file__).resolve().parent
agent = tests.parents[2] / "agent/MiniCPM_Go/app" if len(tests.parents) > 2 else None
if agent and (agent / "voice/live.py").is_file():
    sys.path[:0] = [
        str(agent / folder) for folder in ("voice", "ambient", "runtime", "runtime/tools")
    ]
else:
    sys.path[:0] = [str(tests), "/maixapp/apps/minicpm_go", "/opt/pineacam/minicpm-go/app"]
import websockets, live, ambient_voice


async def demo():
    trace = []

    async def receive(ws):
        trace.append(await ws.recv())
        await ws.send("okay")

    server = await websockets.serve(receive, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    ports = []

    # Windows can retry a TCP SYN for longer than the old fixed restart delay.
    # Re-open the real listener only after the OS has refused the first dial.
    class Dial(websockets.connect):
        async def __aenter__(self):
            nonlocal server
            try:
                return await super().__aenter__()
            except ConnectionRefusedError:
                if len(ports) == 1:
                    server = await websockets.serve(receive, "127.0.0.1", port)
                raise

    def connect():
        ports.append(port)
        return Dial("ws://127.0.0.1:%d" % port, proxy=None)

    try:
        async with live.initial_socket(connect, 12) as ws:
            await ws.send("sample")
            assert await ws.recv() == "okay"
    finally:
        server.close()
        await server.wait_closed()
    assert trace == ["sample"] and len(ports) == 2
    print("websockets", websockets.__version__, "dials", len(ports), "messages", len(trace))


asyncio.run(demo())
