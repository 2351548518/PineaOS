"""Bounded on-board lifecycle check. Numeric driver allocations only, never retain frames."""

from pathlib import Path
import re, sys, time, threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hosted import exercise, maintenance, idle
from device import lamp, counts


def read_cmm():
    info = Path("/proc/ax_proc/mem_cmm_info").read_text()
    sizes = re.search(r"used=(\d+)KB.*block_number=(\d+)", info.splitlines()[-1])
    return tuple(int(v) for v in sizes.groups())


def run(native=False):
    with maintenance():
        token = idle()
        time.sleep(0.45)
        before = read_cmm()
        print("CMM baseline KiB / blocks", *before, flush=True)
        peaks = [before[0]]
        count = [0]
        done = threading.Event()
        failed = threading.Event()

        def sample():
            try:
                while not done.wait(0.14):
                    if lamp() <= 0 or counts() <= 0:
                        failed.set()
                    peaks[0] = max(peaks[0], read_cmm()[0])
                    count[0] += 1
            except Exception:
                failed.set()

        t = threading.Thread(target=sample, daemon=True)
        t.start()
        try:
            for cycle in range(2):
                cases = (
                    ("camera", "classifier", "detector", "line_tracking", "find_blobs")
                    if native
                    else (
                        "human_pose",
                        "self_learn_classifier",
                        "self_learn_tracker",
                        "tracker_counter",
                    )
                )
                for name in cases:
                    assert idle() == token and not failed.is_set()
                    exercise(name, True)
                    time.sleep(0.45)
                    after = read_cmm()
                    print("Released", after, flush=True)
                    assert after[0] <= before[0] + 4096 and after[1] <= before[1] + 4
            assert not failed.is_set()
        finally:
            done.set()
            t.join(1)
            print(
                "CMM before / peak / after KiB",
                before[0],
                peaks[0],
                read_cmm()[0],
                "display checks",
                count[0],
                "interruptions",
                failed.is_set(),
            )


if __name__ == "__main__":
    if sys.argv[1:] not in (["--idle-local"], ["--idle-camera"]) or not __debug__:
        raise SystemExit(2)
    run(sys.argv[1:] == ["--idle-camera"])
