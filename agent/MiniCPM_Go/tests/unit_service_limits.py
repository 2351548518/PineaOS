"""Preflight the staged unit and its child worker in a fresh systemd sandbox."""

from pathlib import Path
import json, os, secrets, sys, tempfile
from contextlib import closing
import hashlib, http.client, socket, sqlite3, time, wave

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
import runtime_limits as qa
import release_service_limits as rel
from release_service_isolation import system, atomic


def stream_test(root, port, token, pid):
    # Reuse only the synthetic completed reminder from the throwaway unit.
    qa.private_root(root)
    with closing(sqlite3.connect(root / "go.db")) as database:
        (jid,) = database.execute(
            "SELECT id FROM jobs WHERE kind='reminder' AND state='done' AND text='runtime26'"
        ).fetchone()
        database.execute("UPDATE jobs SET model='VoxCPM2' WHERE id=?", (jid,))
        database.commit()
    path = root / f"audio-{jid}.wav"
    with path.open("xb") as out:
        with wave.open(out, "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            for i in range(96):
                wav.writeframes(bytes([i]) * 65536)
        os.fchmod(out.fileno(), 0o600)
        os.fchown(out.fileno(), root.stat().st_uid, root.stat().st_gid)

    def peak():
        return int(Path("/proc", str(pid), "status").read_text().split("VmHWM:")[1].split()[0])

    # A paused audio consumer must not stop a second local UI API call.
    before = peak()
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as client:
        client.connect()
        client.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 131072)
        client.request("POST", "/v1/audio", json.dumps({"id": jid}), {"X-Go-Token": token})
        resp = client.getresponse()
        assert resp.status == 200 and resp.getheader("Content-Type") == "audio/wav"
        assert int(resp.getheader("Content-Length")) == path.stat().st_size
        time.sleep(0.15)
        start = time.monotonic()
        assert qa.post(port, token, "home")["key"] == "no"
        delay = round((time.monotonic() - start) * 1000, 2)
        assert delay < 900
        digest = hashlib.sha256()
        while block := resp.read(32768):
            digest.update(block)
        with path.open("rb") as f:
            assert digest.digest() == hashlib.file_digest(f, "sha256").digest()
    delta = peak() - before
    assert 0 <= delta < 3072, delta
    print(
        "verified WAV bytes", path.stat().st_size, "other home ms", delay, "VmHWM delta KiB", delta
    )
    for url, filename in [("/", "index.html"), ("/ui.js", "ui.js")]:
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as client:
            client.request("GET", url)
            reply = client.getresponse()
            assert reply.status == 200 and reply.getheader("Content-Security-Policy")
            assert reply.read() == (rel.v.LIVE.parent / "web" / filename).read_bytes()
    print("verified both static assets")


def main():
    if not __debug__ or os.getuid() != 0:
        raise SystemExit("Use on the paired board only")
    os.umask(0o077)
    binary, unit = rel.candidate()
    test = Path("/run/systemd/system") / ("minicpm-check26-" + secrets.token_hex(8) + ".service")
    assert not test.exists() and not test.is_symlink()
    with (
        tempfile.TemporaryDirectory(dir="/opt/pineacam", prefix=".unit26-") as dst,
        tempfile.TemporaryDirectory(dir="/var/lib", prefix="minicpm-check26-") as data,
    ):
        root = Path(data)
        port, key = qa.prepare(root)
        exe = Path(dst) / "minicpm-go"
        atomic(exe, binary, 0o755)
        Path(dst).chmod(0o755)
        config = unit.decode().split("[Install]")[0].replace("Restart=on-failure", "Restart=no")
        config = config.replace(str(rel.v.DATA), str(root)).replace(
            str(rel.v.LIVE), str(exe) + " " + str(port)
        )
        assert f"WorkingDirectory={root}\n" in config and f"ExecStart={exe} {port}\n" in config
        config += "\nInaccessiblePaths=-/var/lib/minicpm-go\n"
        try:
            with test.open("x") as f:
                f.write(config)
                os.fchmod(f.fileno(), 0o644)
            system("daemon-reload")
            system("start", test.name)
            # Type=simple returns before the sandbox has finished its exec.
            result = qa.exercise(root, port, key)
            pid = int(system("show", test.name, "-p", "MainPID", "--value"))
            assert pid > 1 and Path("/proc", str(pid), "exe").samefile(exe)
            rel.verify_process(pid, root)
            stream_test(root, port, key, pid)
            assert system("show", test.name, "-p", "MainPID", "--value") == str(pid)
            print("sandbox worker verified", json.dumps(result, sort_keys=True), flush=True)
        finally:
            if test.is_file() and not test.is_symlink() and test.read_text() == config:
                system("stop", test.name)
                test.unlink()
                system("daemon-reload")


if __name__ == "__main__":
    main()
