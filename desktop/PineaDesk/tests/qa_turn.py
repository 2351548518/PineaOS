"""Observe lifetimes during the existing paired, opt-in camera QA.
Poll only the host's direct children. No frames, command lines, app input or data.
"""

import json, sys, os, time, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_camera_release import exercise
from qa_resume import check

CG = Path("/sys/fs/cgroup/system.slice/pineadesk.service/cgroup.procs")


def observe(pid, stop, rows):
    seen = ()
    started = time.monotonic()
    while not stop.wait(0.029):
        try:
            state = Path("/run/pineadesk/state").read_text().strip().split(maxsplit=1)
            if len(state) != 2 or state[0] != str(pid):
                return
            children = CG.read_text().split()
            current = []
            for child in sorted(children):
                try:
                    proc = Path("/proc", child)
                    fields = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
                    if fields[1] != str(pid):
                        continue
                    cwd = os.readlink(proc / "cwd")
                    kind = {"/maixapp/apps/camera": "cam", "/maixapp/apps/pinea_desk": "warm"}.get(
                        cwd
                    )
                    if kind is None:
                        continue
                    current.append(
                        (int(child), kind, int(fields[17]), int(fields[11]) + int(fields[12]))
                    )
                except (OSError, ValueError):
                    pass
            if state[1] not in {"home", "active camera", "loading camera", "returning"}:
                return
            key = state[1], [(p, k) for p, k, *_ in current]
            if key != seen:
                rows.append([round((time.monotonic() - started) * 1000), state[1], current])
                seen = key
        except (OSError, ValueError):
            return


def run():
    state = Path("/run/pineadesk/state").read_text().split()
    check(state[1:] == ["home"], "Not idle")
    pid = int(state[0])
    check(
        (Path("/proc", str(pid)) / "exe").resolve()
        == Path("/usr/local/libexec/pineadesk/frontend21"),
        "Unexpected renderer",
    )
    check(str(pid) in CG.read_text().split(), "Missing child list")
    stop = threading.Event()
    rows = []
    worker = threading.Thread(target=observe, args=(pid, stop, rows))
    worker.start()
    try:
        exercise(rounds=3)
    finally:
        stop.set()
        worker.join()
    for row in rows:
        print("process_ms", json.dumps(row))
    check(sum(row[1] == "active camera" for row in rows) >= 4, "Incomplete sample")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle-camera"] or os.getuid() != 0:
        raise SystemExit(2)
    run()
