"""Run the installed controller with synthetic PCM only. Never load the Maix device modules."""

from pathlib import Path
import sys, time, secrets, subprocess, tempfile, os, resource

APP = Path("/maixapp/apps/minicpm_go")
sys.path.insert(0, str(APP))
import main, harness, live
from live_roundtrip import Synthetic


class Media(Synthetic):
    async def open(self, video=False):
        assert not video
        self.closed = False

    async def close(self):
        self.closed = True


if __name__ == "__main__":
    assert sys.argv[1:] == ["--map"], "Use --map to opt into a short, paid test"
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        harness.DATA = Path(tmp)
        harness.PORT = 18772
        live.BUSY = harness.DATA / "mock-busy"
        # This marker only tells the isolated daemon to advertise a configured key.
        # The real credential stays in its usual location and is used by protocol.connect.
        (harness.DATA / "map.key").write_text("synthetic-test-marker")
        for name in ("admin.token", "voice.token"):
            (harness.DATA / name).write_text(secrets.token_hex(32))
        proc = subprocess.Popen(["/opt/pineacam/minicpm-go/minicpm-go", str(harness.PORT)], cwd=tmp)
        fake = Media()
        live.DeviceMedia = lambda: fake
        controller = live.Live()
        ui = main.Panel(harness.call, controller)
        try:
            time.sleep(0.4)
            assert proc.poll() is None
            assert Path(main.__file__).parent == APP == Path(live.__file__).parent
            assert not harness.call("timeline")["events"]
            ui.render()
            action = ui.tap(263, 422)
            assert action == "voice"
            controller.start(action)
            start = time.monotonic()
            while time.monotonic() - start < 60 and controller.active:
                ui.render()
                entries = harness.call("timeline")["events"]
                kinds = [e["kind"] for e in entries]
                if fake.out and "note" in kinds and "assistant" in kinds:
                    break
                time.sleep(0.4)
            print(
                "events",
                kinds,
                "pcm out",
                fake.out,
                "peak KB (without hardware)",
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            )
            assert ui.tap(535, 425) == "stop"
            controller.stop(wait=True)
            assert fake.closed and not live.BUSY.exists() and not controller.active
            assert "user" in kinds and "assistant" in kinds and kinds.count("note") == 1
            assert any("万用表" in e["text"] for e in entries if e["kind"] == "note")
            assert "maix" not in sys.modules
            print("PASS installed UI -> live loop -> isolated tool -> chat history -> stop")
        finally:
            if controller.active:
                controller.stop(wait=True)
            proc.terminate()
            proc.wait(4)
