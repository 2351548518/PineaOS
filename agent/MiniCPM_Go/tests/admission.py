"""Check worker admission against a disposable binary, database and loopback port.

python3 -IBu tests/admission.py native/minicpm-go
No signals or rlimit changes are directed to an existing service or process group.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime_limits as qa


def run(exe, work):
    import resource

    work.mkdir(mode=0o700)
    port, token = qa.prepare(work)
    user = qa.account()
    voice = work / "voice.token"
    assert voice.is_file() and not voice.is_symlink() and voice.stat().st_nlink == 1
    voice_token = voice.read_text().strip()
    assert voice_token != token and len(voice_token) == 64
    assert not (work / "map.key").exists()
    child = subprocess.Popen(
        [str(exe), str(port)],
        cwd=work,
        env={"PATH": "/usr/bin:/bin"},
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        umask=0o077,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=qa.limits,
        start_new_session=True,
    )
    proc = Path("/proc", str(child.pid))

    def verify_child():
        assert child.poll() is None
        assert (proc / "exe").samefile(exe) and (proc / "cwd").samefile(work)

    def set_soft(before, after):
        # prlimit applies to this one unreaped child only. The kernel counts
        # tasks by UID but checks the calling process's own soft limit at fork.
        verify_child()
        assert resource.prlimit(child.pid, resource.RLIMIT_NPROC) == (before, 10)
        resource.prlimit(child.pid, resource.RLIMIT_NPROC, (after, 10))
        assert resource.prlimit(child.pid, resource.RLIMIT_NPROC) == (after, 10)

    def tasks(**args):
        return qa.post(port, token, "tasks", **args)

    def rows():
        return {str(t["id"]): t for t in tasks(op="list")["jobs"]}

    try:
        deadline = qa.CLOCK() + 5
        while True:
            verify_child()
            try:
                assert qa.post(port, token, "home")["key"] == "no"
                break
            except ConnectionRefusedError:
                assert qa.CLOCK() < deadline, "startup timed out"
                time.sleep(0.05)
        assert not rows()
        set_soft(10, 2)
        workers = [str(tasks(op="add", kind="terminal", text="calc 6*7")["id"]) for _ in range(6)]
        begin = qa.CLOCK()
        reminder = str(tasks(op="add", kind="reminder", text="admission27")["id"])
        latency = None
        # Hold for more than one sample. All six workers precede the reminder.
        while qa.CLOCK() - begin < 2:
            current = rows()
            assert all(current[j]["state"] == "queued" for j in workers), "worker escaped admission"
            if latency is None and current[reminder]["state"] == "done":
                latency = round((qa.CLOCK() - begin) * 1000, 1)
            time.sleep(0.08)
        assert latency is not None and latency < 1300, ("reminder starved", latency)
        start = qa.CLOCK()
        assert qa.post(port, voice_token, "tasks", op="get", id=reminder)["state"] == "done"
        voice_ms = round((qa.CLOCK() - start) * 1000, 1)
        assert voice_ms < 1200, "voice tool loopback stalled"
        set_soft(2, 10)
        start = qa.CLOCK()
        while True:
            current = rows()
            assert all(current[j]["state"] in ("queued", "running", "done") for j in workers)
            if all(current[j]["state"] == "done" for j in workers):
                break
            assert qa.CLOCK() - start < 18, "did not resume"
            time.sleep(0.12)
        assert all(current[j]["output"].strip() == "42" for j in workers)
        verify_child()
        return {
            "queued_during_pressure": len(workers),
            "reminder_ms": latency,
            "voice_api_ms": voice_ms,
            "completed_after_release": len(workers),
            "resume_all_ms": round((qa.CLOCK() - start) * 1000, 1),
        }
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=6)


def main(argv):
    if not __debug__ or len(argv) != 1 or sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit("Use as root on the paired board: tests/admission.py native/minicpm-go")
    os.umask(0o077)
    src = Path(argv[0]).resolve(strict=True)
    base = Path("/opt/pineacam")
    for path in (src, base):
        assert path.resolve(strict=True) == path
        assert path.stat().st_uid == 0 and not path.stat().st_mode & 0o022
    assert src.is_file() and qa.PRODUCTION not in src.parents
    with tempfile.TemporaryDirectory(dir=base, prefix=".admission27-") as temp:
        folder = Path(temp)
        exe = folder / "candidate.elf"
        shutil.copyfile(src, exe)
        exe.chmod(0o755)
        folder.chmod(0o755)
        print(json.dumps(run(exe, folder / "work"), sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
