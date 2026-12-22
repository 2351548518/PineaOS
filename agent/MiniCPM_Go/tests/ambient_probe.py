"""Short camera test on an idle PineaDesk, no events or images reported."""

from pathlib import Path
import os, sys, time, socket, subprocess, re, json

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parent / "desk/tools"), str(ROOT / "app")]
from activate import idle
from device import counts, lamp, state, DEVICE_OPEN, pressed
from live import resources
from pet_local import environment, health


def cmm():
    return int(re.search(r'used=(\d+)KB', Path('/proc/ax_proc/mem_cmm_info').read_text())[1])


def sample(pid):
    base = Path('/proc') / str(pid)
    row = (base / 'stat').read_text().split(') ')[1].split()
    memory = next(
        int(s.split()[1])
        for s in (base / 'smaps_rollup').read_text().splitlines()
        if s.startswith('Pss:')
    )
    return (int(row[11]) + int(row[12])) / os.sysconf('SC_CLK_TCK'), memory


def test():
    token = idle()
    health()
    baseline = cmm()
    start = time.monotonic()
    first = counts()
    with DEVICE_OPEN() as touch, resources():
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with child:
            proc = subprocess.Popen(
                [sys.executable, "-IBu", str(ROOT / "app/ambient_sensor.py"), str(child.fileno())],
                pass_fds=(child.fileno(),),
                env=environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            parent.settimeout(0.2)
            ready = 0
            n = 0
            while time.monotonic() - start < 19:
                assert state() == str(token[0]) + " home" and not pressed(touch.fileno())
                assert counts() >= first > 0 and lamp() > 0
                try:
                    p = parent.recv(32)
                except TimeoutError:
                    p = b"-"
                if p in (b"", b"error"):
                    raise RuntimeError("sensor failed")
                if p == b"ready":
                    ready = time.monotonic()
                    init = sample(proc.pid)[0]
                    high = cmm()
                if p == b"alive":
                    n += 1
                if ready and time.monotonic() - ready > 7:
                    cpu, mem = sample(proc.pid)
                    print(
                        json.dumps(
                            dict(
                                ready_ms=round((ready - start) * 1000),
                                pss_mib=round(mem / 1024, 2),
                                cpu=round((cpu - init) * 100 / (time.monotonic() - ready), 2),
                                cmm_mib=round((high - baseline) / 1024, 1),
                                heartbeats=n,
                            )
                        )
                    )
                    assert n >= 2
                    break
            else:
                raise TimeoutError("No sensor")
        finally:
            stop = time.monotonic()
            parent.close()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            print("stop ms", round((time.monotonic() - stop) * 1000), "code", proc.returncode)
    time.sleep(0.3)
    print("residual KiB", cmm() - baseline)
    assert proc.returncode == 0 and idle() == token and cmm() <= baseline + 256


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--camera"]:
        raise SystemExit("needs --camera")
    test()
