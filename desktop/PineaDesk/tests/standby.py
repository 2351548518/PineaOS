"""Compare the legacy eager OpenCV preload with the active SDK on the paired board.
No screen output, real touches, benchmark jobs, user data or camera work.
"""

from pathlib import Path
import os, sys, tempfile, time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app"), str(ROOT / "tests")]
from verify_buddy import maintenance
from activate import idle
from bridge_check import Quiet
import session


def measure(variant):
    row = []
    with session.Session(None) as client:
        proc = client.proc
        while not client.warmed:
            assert client.step(None, None)
        warm = time.monotonic() - client.started
        path = Path("/proc", str(proc.pid))
        pss = int(
            next(
                x.split()[1]
                for x in (path / "smaps_rollup").read_text().splitlines()
                if x.startswith("Pss:")
            )
        )
        maps = (path / "maps").read_text()
        cpu = sum(
            map(int, (path / "stat").read_text().rsplit(") ", 1)[1].split()[11:13])
        ) / os.sysconf("SC_CLK_TCK")

        def frame(op, data):
            assert op == b'R' and len(data) == 921600
            row.append(round((time.monotonic() - client.started) * 1000))
            client.request_stop()

        client.wake("benchmark")
        while client.step(frame, Quiet()):
            pass
        assert client.finished and row
    proc.wait(5)
    assert proc.returncode == 0
    print(
        variant,
        "ready_ms",
        round(warm * 1000),
        "cpu_ms",
        round(cpu * 1000),
        "pss_kib",
        pss,
        "cv2",
        ("cv2" in maps),
        "numpy",
        ("numpy" in maps),
        "wake_ui_ms",
        row[0],
        flush=True,
    )


def run():
    with maintenance(), tempfile.TemporaryDirectory(dir='/run') as t:
        token = idle()
        source = ROOT / 'app'
        stage = session.HERE = Path(t)
        for f in ("session.py", "pacing.py"):
            (stage / f).write_bytes((source / f).read_bytes())
        raw = (source / 'client.py').read_text()
        begin = (
            raw.index("        # Go/IMU")
            if "        # Go/IMU" in raw
            else raw.index("        # SDK16 preload")
        )
        end = raw.index('        if (SDK_ROOT/"sdk/pinea_runtime.py")', begin)
        for variant in (
            ("lean", "pages", "pages", "lean", "pages", "lean")
            if sys.argv[1] == "--pages"
            else ("legacy", "target", "target", "legacy", "legacy", "target")
        ):
            assert idle() == token
            addon = (
                "        import numpy,cv2\n"
                if variant == "legacy"
                else (raw[begin:end] if "# SDK16 preload" in raw else "")
            )
            current = raw[:begin] + addon + raw[end:]
            if variant in ("lean", "pages"):
                tune = (
                    "import ctypes;dll=ctypes.CDLL(None);assert dll.prctl(41,1,0,0,0)==0"
                    if variant == "pages"
                    else "pass"
                )
                current = current.replace(
                    "priority=lower_priority()", "priority=lower_priority()\n        " + tune
                )
                current = current.replace(
                    "link.sendall(b'W')",
                    "import ctypes;ctypes.CDLL(None).malloc_trim(0)\n        link.sendall(b'W')",
                )
            (stage / "client.py").write_text(current)
            measure(variant)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["--idle"], ["--pages"]):
        raise SystemExit(2)
    run()
