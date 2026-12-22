"""In-memory-only workloads and synthetic UI. Run from the staging tree."""

from pathlib import Path
import json, os, sys, tempfile, time, secrets, subprocess, gc

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]
from panel import Panel
import extensions, background, harness


def run(seconds):
    with tempfile.TemporaryDirectory() as work:
        os.umask(0o077)
        harness.DATA = extensions.STATE = background.UI = Path(work)
        background.TALK = background.UI / "talk.json"
        harness.PORT = 18779
        for role in ("voice", "admin"):
            (harness.DATA / (role + ".token")).write_text(secrets.token_hex(32))
        # Dummy presence only. No approved inference, no external connection.
        (harness.DATA / "map.key").write_text("offline-fixture")
        proc = subprocess.Popen([str(ROOT / "native/minicpm-go"), str(harness.PORT)], cwd=work)
        try:
            time.sleep(0.35)
            p = Panel(harness.call)
            p.render()
            assert proc.poll() is None
            auth = harness.Harness(p.sid)
            req = auth.invoke(
                "fixed", "go_team", dict(team="decision", op="add", text="6 x 7", utterance="计算")
            )
            assert req.get("state") == "review", req.get("error")
            assert auth.invoke("fixed", "go_team", {}) == req
            job = harness.call("tasks", op="get", id=req["id"])
            assert job["state"] == "review" and str(job["verify"]) == "2"
            p.handle(("job", job))
            assert "5 次" in p.item["body"]
            harness.call("tasks", op="cancel", id=req["id"])
            print(
                "PASS voice -> deduplicated team request -> on-screen review -> cancel", flush=True
            )
            start = time.monotonic()
            frames = 0
            records = []
            sequence = [
                "home",
                "teams",
                "market",
                "community",
                "lens",
                "exchange",
                "hosts",
                "devices",
                "local",
            ]
            while time.monotonic() - start < seconds:
                t = time.monotonic()
                if frames % 10 == 0:
                    gc.collect()
                    fields = Path("/proc/self/status").read_text()
                    m = dict(
                        elapsed=round(t - start, 1),
                        frames=frames,
                        fds=len(list(Path("/proc/self/fd").iterdir())),
                        rss_kib=int(fields.split("VmRSS:")[1].split()[0]),
                        service_kib=int(harness.call("background")["memory_kb"]),
                    )
                    records.append(m)
                    print(json.dumps(m), flush=True)
                p.handle("lab:" + sequence[frames % len(sequence)])
                assert len(p.render().tobytes()) == 921600
                assert not any(xy == (20, 250, 310, 332) for xy, key in p.actions)
                if frames % 17 == 0:
                    p.goto("首页")
                    p.render()
                frames += 1
                time.sleep(max(0, 1 - (time.monotonic() - t)))
            print(
                "PASS",
                frames,
                "frames",
                len(records),
                "samples",
                round(time.monotonic() - start, 1),
                "seconds",
            )
        finally:
            proc.terminate()
            proc.wait(5)


if __name__ == "__main__":
    run(max(3, min(86400, int(sys.argv[1]))))
