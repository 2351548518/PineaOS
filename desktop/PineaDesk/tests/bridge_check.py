"""Headless checks. No display hardware or physical touch opened by the parent."""

from pathlib import Path
import time, sys, os

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from session import Session, SIZES, verified
from registry import list_apps


class Quiet:
    def available(self):
        return False

    def read(self):
        return 0, 0, 0


def check(name, warm=False):
    assert verified(name)
    ticks = []

    def put(fmt, raw):
        assert len(raw) == SIZES[fmt]
        if len(ticks) < 2:
            ticks.append((fmt, round((time.monotonic() - session.started) * 1000)))

    if warm:
        import select

        idle = Session(None).__enter__()
        assert select.select([idle.sock], [], [], 6)[0] and idle.sock.recv(1) == b'W'
        stat = Path(f"/proc/{idle.proc.pid}/smaps_rollup")
        if stat.is_file():
            print(
                [
                    s
                    for s in stat.read_text().splitlines()
                    if s.startswith(('Rss:', 'Pss:', 'Private_Dirty:'))
                ]
            )
        print("standby in ms", round(1000 * (time.monotonic() - idle.started)))
        client = idle.wake(name)
    else:
        client = Session(name)
    # A static Go timeline no longer transmits a duplicate second frame.
    want = 1 if name == "minicpm_go" else 2
    with client as session:
        proc = session.proc
        while session.step(put, Quiet()):
            if session.frames >= want:
                session.request_stop()
            if time.monotonic() - session.started > 12:
                raise TimeoutError("Client not responding")
    proc.wait(4)
    print(name, ticks, "clean", session.finished, "exit", proc.returncode, flush=True)
    assert len(ticks) == want and session.finished and proc.returncode == 0


if __name__ == "__main__":
    print(
        "Available",
        len(list_apps()),
        [(n, verified(n)) for n in ("minicpm_go", "benchmark")],
        flush=True,
    )
    if sys.argv[1:] == ["--dry-apps"]:
        for name in ("minicpm_go", "benchmark"):
            check(name)
    if sys.argv[1:] == ["--warm"]:
        for name in ("minicpm_go", "benchmark"):
            check(name, True)
