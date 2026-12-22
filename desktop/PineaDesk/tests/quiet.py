"""Hosted SDK idle/interaction control on the live desktop tree with synthetic inputs."""

import os, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests"), "/maixapp/apps/pinea_desk"]
from verify_buddy import maintenance
from activate import idle

sys.path.insert(0, "/maixapp/apps/pinea_desk")
from session import Session
from main import Gate
from navigation import EdgeFilter
from bridge_check import Quiet


def measure():
    class Input(Quiet):
        calls = 0

        def available(self, timeout=0):
            if timeout:
                time.sleep(timeout * 0.001)
            return False

        def read(self):
            self.calls += 1
            return 0, 0, 0

    class TestGate(Gate):
        n = 0

        def read(self):
            self.n += 1
            return super().read()

    def display(op, data):
        assert len(data) == 921600 and op == b"R"

    def clock(pid):
        parts = Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()
        return sum(map(int, parts[11:13])) / os.sysconf("SC_CLK_TCK")

    token = idle()
    gate = TestGate(Input())
    gate.enabled = True
    gate.intercept = EdgeFilter(lambda _: None)
    with Session(None) as current:
        while not current.warmed:
            assert current.step(None, None)
        current.wake("local_chat")
        while not current.frames or time.monotonic() - current.started < 1.5:
            assert current.step(display, gate)
        t = time.monotonic()
        a, b = clock(os.getpid()), clock(current.proc.pid)
        before = gate.n
        while time.monotonic() - t < 7:
            assert current.step(display, gate)
        dt = time.monotonic() - t
        print(
            "Static UI polls/s",
            round((gate.n - before) / dt, 1),
            "CPU host/client %",
            round((clock(os.getpid()) - a) * 100 / dt, 2),
            round((clock(current.proc.pid) - b) * 100 / dt, 2),
            flush=True,
        )
        current.request_stop()
        while current.step(display, gate):
            pass
        assert current.finished
    assert token == idle()


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle"]:
        raise SystemExit(2)
    with maintenance():
        measure()
