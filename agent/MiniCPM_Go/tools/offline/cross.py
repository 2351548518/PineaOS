"""Cross-compile the agent and its offline ARM64 tests with a local Zig toolchain."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
DESK = ROOT.parents[1] / "desktop/PineaDesk"
CACHE = ROOT / "build/env70"
LIB = CACHE / "sys"
ZIG = Path(os.getenv("PINEA_ZIG", DESK / "native/.cross21/ziglang/zig.exe")).resolve()
LIBS = (
    "libcurl.so.4",
    "libcrypto.so.3",
    "libcjson.so.1",
    "libsqlite3.so.0",
    "libstdc++.so.6",
    "libgcc_s.so.1",
)
SUITE = (
    "native_replay",
    "environment",
    "board_catalog",
    "summary",
    "native_integration",
    "session_repair",
    "adaptive_runtime",
    "native_map",
    "o5_native",
    "receipts",
    "window_receipts",
    "predicate",
    "native_safety",
    "runtime_artifacts",
    "answer_delivery",
    "loop",
    "native_binding",
    "native_scratch",
    "native_program",
    "program",
    "window_handoff",
    "provenance",
    "evidence",
    "discovery",
    "native_recovery",
    "operands",
    "list_condition",
    "context_layers",
)
WORKER = "worker53"
WINDOW_QA = "window_qa"
SERVICE = "native_service"


def compile_one(name):
    source = Path("native/agent/tests") / (name + ".cpp")
    if name in (WORKER, WINDOW_QA):
        source = Path("native/agent/main.cpp")
    elif name == SERVICE:
        source = Path("native/main.cpp")
    elif not (ROOT / source).is_file():
        source = Path("tests") / (name + ".cpp")
    flags = [
        ZIG,
        "cc",
        "-target",
        "aarch64-linux-gnu.2.35",
        "-std=c++17",
        "-fexceptions",
        "-fcxx-exceptions",
        "-nostdinc++",
        "-I",
        LIB / "c++/11",
        "-I",
        LIB / "aarch64-linux-gnu/c++/11",
        "-I",
        LIB / "c++/11/backward",
        "-I",
        LIB,
        "-I",
        LIB / "aarch64-linux-gnu",
        "-I",
        "native/agent",
        "-Os",
        "-D_FORTIFY_SOURCE=2",
        "-fstack-protector-strong",
        "-fPIE",
        "-pie",
        "-Wl,-z,now",
        "-Wl,-z,relro",
        "-pthread",
        "-s",
        *(LIB / k for k in LIBS),
        "-lm",
        "-lc",
        "-Wno-unqualified-std-cast-call",
        "-Wall",
        "-Wextra",
    ]
    if name == SERVICE:
        flags += [ROOT / "build/libruntime.a", "-ldl"]
    elif name == WINDOW_QA:
        # Same test-only switch as build_worker.py. This binary talks to a
        # live desktop from a disposable DB. Never include it in SUITE or a release.
        flags += ["-DPINEA_TEST_ONLY", "-DPINEA_QA53"]
    # The inventory test also measures projection time on the target.
    elif name not in (WORKER, "environment"):
        flags += ["-O0", "-U_FORTIFY_SOURCE"]
    log = CACHE / (name + ".compile")
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        stage = Path(folder) / name
        with log.open("wb") as stream:
            result = subprocess.run([*flags, source, "-o", stage], cwd=ROOT, stderr=stream)
        if result.returncode:
            print(name, "failed, see", log, flush=True)
            return False
        body = stage.read_bytes()
        if body[:6] != b"\x7fELF\x02\x01" or body[18:20] != b"\xb7\0":
            raise ValueError("Expected a little-endian AArch64 ELF")
        os.replace(stage, CACHE / name)
        print(name, hashlib.sha256(body).hexdigest(), flush=True)
    return True


def main(names):
    names = names or (WORKER, *SUITE)
    if len(names) != len(set(names)) or not set(names) <= {*SUITE, WORKER, SERVICE, WINDOW_QA}:
        raise SystemExit(
            "Use distinct test names, native_service, worker53, window_qa or none for the offline suite."
        )
    if not ZIG.is_file() or not all((LIB / file).is_file() for file in (*LIBS, "sqlite3.h")):
        raise SystemExit("Missing Zig or local C++ SDK. See tools/offline/README.md.")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(compile_one, names))
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
