"""Offline C++17 build for the board and optional same-source host tests."""

import argparse
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "native/voice/bridge.cpp"
OUT = ROOT / "build/voice52"
CACHE = ROOT.parents[1] / "desktop/PineaDesk/native/.cross21"
ZIG = CACHE / "ziglang/zig.exe"


def build(host=False, zig=ZIG, out=OUT):
    win = host and os.name == "nt"
    out.mkdir(exist_ok=True, parents=True)
    dest = out / (
        "voice52-host.dll" if win else "libgo_voice52-host.so" if host else "libgo_voice52.so"
    )
    if zig.exists():
        arch = "x86_64-windows-gnu" if win else "native" if host else "aarch64-linux-gnu"
        compiler = [str(zig), "c++", "-target", arch]
    elif host and not win or platform.machine() == "aarch64":
        compiler = ["g++"]
    else:
        raise RuntimeError("Supply --zig for cross-builds")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        artifact = Path(tmp) / dest.name
        cmd = compiler + [
            "-std=c++17",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fno-exceptions",
            "-fno-rtti",
            "-nostdlib",
            "-fno-stack-protector",
            "-shared",
            "-s",
        ]
        if not win:
            cmd += ["-fPIC", "-Wl,-z,defs", "-Wl,-z,noexecstack"]
        subprocess.run([*cmd, str(SRC), "-o", str(artifact)], check=True)
        raw = artifact.read_bytes()
        if not host and (raw[:6] != b"\x7fELF\x02\x01" or raw[16:20] != b"\x03\x00\xb7\x00"):
            raise RuntimeError("Expected a little-endian AArch64 shared library")
        os.replace(artifact, dest)
    print(dest, len(raw), hashlib.sha256(raw).hexdigest())
    return dest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--host", action="store_true", help="also build a host copy for the offline comparison"
    )
    p.add_argument("--zig", type=Path, default=ZIG)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    build(False, args.zig, args.out)
    if args.host:
        build(True, args.zig, args.out)
