"""Opt-in real MAP test using exclusively bundled synthetic voice and temporary SQLite."""

import sys, os, asyncio, tempfile, secrets, subprocess, time
from pathlib import Path
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import live, protocol, harness


class Synthetic:
    def __init__(self):
        with wave.open(str(protocol.REFERENCE)) as f:
            assert f.getparams()[:3] == (1, 2, 16000)
            self.raw = f.readframes(480000)
        self.index = 0
        self.out = 0

    async def sample(self, owner):
        await asyncio.sleep(1)
        i = self.index
        self.index += 32000
        return live.encode_pcm(self.raw[i : i + 32000].ljust(32000, b"\0")), None

    async def play(self, pcm):
        self.out += len(pcm)


async def run():
    state = harness.call("timeline")
    assert not state["events"]
    h = harness.Harness(state["session"]["id"])
    media = Synthetic()
    controller = live.Live()
    controller.casual = "--casual" in sys.argv
    async with protocol.connect(controller.casual) as ws:
        await protocol.handshake(
            ws, list(harness.SCHEMA.values()), notify=lambda _: None, casual=controller.casual
        )
        print("Ready", "4.5" if controller.casual else "o5", flush=True)

        class Trace:
            send = ws.send
            seen = set()

            async def recv(self):
                import json

                raw = await ws.recv()
                e = json.loads(raw)
                key = (e["type"], e.get("kind"))
                if key not in self.seen:
                    print(key, sorted(e), flush=True)
                    self.seen.add(key)
                return raw

        task = asyncio.create_task(controller.converse(Trace(), h, media))
        try:
            for _ in range(42):
                await asyncio.sleep(0.5)
                if task.done():
                    task.result()
                    break
                rows = harness.call("timeline")["events"]
                kinds = [it["kind"] for it in rows]
                if "assistant" in kinds and media.out and (controller.casual or "note" in kinds):
                    break
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await ws.send('{"type":"session.close"}')
    print(
        "isolated events",
        kinds,
        "S16 bytes",
        media.out,
        "inputs",
        media.index // 32000,
        "tools",
        len(h.calls),
        flush=True,
    )
    if not controller.casual:
        assert kinds.count("note") == 1 and "user" in kinds
        assert any("万用表" in e["text"] for e in rows if e["kind"] == "note")
    assert "assistant" in kinds and media.out > 1000


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        harness.DATA = Path(tmp)
        harness.PORT = 18771
        for name in ("admin.token", "voice.token"):
            (harness.DATA / name).write_text(secrets.token_hex(32))
        proc = subprocess.Popen([str(ROOT / "native/minicpm-go"), str(harness.PORT)], cwd=tmp)
        try:
            time.sleep(0.3)
            assert proc.poll() is None
            asyncio.run(run())
        except Exception as e:
            print(
                "Test failed",
                type(e).__name__,
                getattr(getattr(e, "response", None), "status_code", None),
            )
            sys.exit(1)
        finally:
            proc.terminate()
            proc.wait(5)
