"""Explicit opt-in smoke test. Synthetic speech only. Does not open hardware."""

import asyncio
import json
import os
import sys
import time
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]
import protocol as wire
import worker


async def test():
    import numpy as np

    os.umask(0o077)
    cache = ROOT / "build" / "synthetic.wav"
    if not cache.exists():
        os.chdir(wire.DATA)
        job = {"id": "-probe-" + str(os.getpid()), "text": "帮我记一条笔记，明天带上万用表。"}
        worker.speech(job)
        Path(f"audio-{job['id']}.wav").replace(cache)
    with wave.open(str(cache)) as wav:
        assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
        raw = np.frombuffer(wav.readframes(16000 * 30), "<i2").astype("float32") / 32768
        samples = np.interp(
            np.arange(0, len(raw), wav.getframerate() / 16000), np.arange(len(raw)), raw
        ).astype("<f4")
    print("synthetic seconds", round(len(samples) / 16000, 1), flush=True)
    if (ROOT / "app" / "schema.py").exists():
        from schema import definitions

        tools = definitions()
    else:
        tools = [
            {
                "name": "go_note",
                "description": "记一条笔记",
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}, "utterance": {"type": "string"}},
                    "required": ["text", "utterance"],
                },
            }
        ]
    async with wire.connect() as ws:
        await wire.handshake(ws, tools, notify=lambda s: print(s, flush=True))
        print("session.created", flush=True)
        used = set()
        out = 0
        for seq in range(15):
            buf = samples[seq * 16000 : seq * 16000 + 16000].tobytes().ljust(64000, b"\0")
            await ws.send(json.dumps(wire.audio_packet(seq, buf)))
            while True:
                e = json.loads(await asyncio.wait_for(ws.recv(), 15))
                t = e["type"]
                if t not in used:
                    print(t, sorted(e), flush=True)
                    used.add(t)
                if t in ("error", "response.warning", "session.closed"):
                    print(e.get("reason"), e.get("code"), str(e.get("message", ""))[:110])
                    if t != "response.warning":
                        return
                if t == "response.tool_call.done":
                    name, args = wire.parse_tool(e)
                    print("synthetic invocation", name, sorted(args))
                    await ws.send(
                        json.dumps(
                            wire.tool_result(
                                e["tool_call_id"], {"message": "测试已接收，未实际写入"}
                            )
                        )
                    )
                if t == "response.spoken.delta":
                    print(
                        "voice",
                        len(e.get("audio") or ""),
                        len(wire.spoken(e)),
                        type(e.get("audio")).__name__,
                    )
                    out += len(e.get("audio") or "")
                if t == "response.spoken.end" and e.get("reason") == "turn_eos" and out:
                    break
                if t == "response.unit.committed":
                    break
            if out and "response.tool_call.done" in used and seq > 5:
                break
        await ws.send(json.dumps({"type": "session.close"}))
        print("audio", out, "tool", "response.tool_call.done" in used, flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(test())
    except Exception as e:
        print(
            type(e).__name__,
            getattr(e, "code", None),
            getattr(getattr(e, "response", None), "status_code", None),
            str(e)[:120] if type(e) == RuntimeError else "",
        )
        sys.exit(1)
