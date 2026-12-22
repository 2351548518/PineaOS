"""Serialize staged Go agent and offline test builds on a small Linux board."""

from contextlib import contextmanager
from pathlib import Path
import fcntl
import os
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
SOURCES = {
    "worker51": "native/agent/main.cpp",
    "safety51-test": "tests/native_safety.cpp",
    "loop51-test": "native/agent/tests/loop.cpp",
    "worker52": "native/agent/main.cpp",
    "service52": "native/main.cpp",
    "recovery52": "tests/native_recovery.cpp",
    "window53": "native/agent/main.cpp",
    "worker53": "native/agent/main.cpp",
}


def free_mib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    raise RuntimeError("MemAvailable missing")


@contextmanager
def slot(minimum=330):
    BUILD.mkdir(exist_ok=True)
    with open(BUILD / ".agent-build.lock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("An agent build is already in progress")
        for p in Path("/proc").glob("[0-9]*/comm"):
            try:
                other = p.read_text().strip() in ("cc1plus", "rustc", "clang", "ld.lld")
            except OSError:
                continue
            if other:
                raise SystemExit("Another compiler is already running")
        if free_mib() < minimum:
            raise SystemExit("Insufficient memory to build, no process started")
        yield f.fileno()


def compile_one(name, low_memory=False):
    if name not in SOURCES:
        raise ValueError(name)
    if low_memory and name != "worker53":
        raise ValueError("low memory profile is only validated for worker53")
    # Trade compile time for lower GCC peak memory on a board with no
    # swap. Preserve the runtime reserve, hardening and atomic publication.
    tuning = (
        [
            "--param=ggc-min-expand=2",
            "--param=ggc-min-heapsize=2048",
            "-fno-var-tracking",
            "-fno-inline-functions",
            "-fno-ipa-cp-clone",
        ]
        if low_memory
        else ["--param=ggc-min-expand=10", "--param=ggc-min-heapsize=8192", "-fno-var-tracking"]
    )
    timeout = 620 if low_memory else 210
    tmp = BUILD / (name + ".part-" + str(os.getpid()))
    output = BUILD / name
    with slot(300 if low_memory else 330) as lock:
        args = [
            "g++",
            "-std=c++17",
            "-Os" if name.startswith(("worker", "service")) else "-O0",
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            *tuning,
            "-fstack-protector-strong",
            "-D_FORTIFY_SOURCE=2",
            "-Wl,-z,relro,-z,now",
            "-s",
            "-I",
            "native/agent",
            SOURCES[name],
            "-o",
            str(tmp),
        ]
        if name == "service52":
            args += ["build/libruntime.a", "-ldl", "-lm"]
        if name == "window53":
            args += ["-DPINEA_TEST_ONLY", "-DPINEA_QA53"]
        args += ["-lcurl", "-lcrypto", "-lcjson", "-lsqlite3", "-pthread"]
        start = time.monotonic()
        lowest = free_mib()
        proc = subprocess.Popen(args, cwd=ROOT, pass_fds=(lock,), start_new_session=True)
        try:
            while proc.poll() is None:
                time.sleep(0.25)
                available = free_mib()
                lowest = min(lowest, available)
                if available < 48 or time.monotonic() - start > timeout:
                    raise RuntimeError("Build budget exhausted, kept previous binary")
            if proc.returncode:
                raise SystemExit(proc.returncode)
            with tmp.open("rb") as f:
                head = f.read(20)
            if head[:6] != b"\x7fELF\x02\x01" or head[18:20] != b"\xb7\0":
                raise RuntimeError("Not ARM64")
            os.replace(tmp, output)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            tmp.unlink(missing_ok=True)
            print(
                name, "minimum available MiB", lowest, "seconds", round(time.monotonic() - start, 2)
            )


if __name__ == "__main__":
    low = sys.argv[1:] == ["worker53", "--low-memory"]
    if not low and (len(sys.argv) != 2 or sys.argv[1] not in SOURCES):
        raise SystemExit("expected one of " + ", ".join(SOURCES) + " or worker53 --low-memory")
    compile_one(sys.argv[1], low)
