"""Offline PC -> ARM64 build. Uses only the paired PineaSDK Rust and linker sysroot."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[2]
SDK = PROJECT.parents[1] / "frameworks/PineaSDK/build"
TOOLCHAIN = Path(os.environ.get("PINEA_TOOLCHAIN", SDK / "toolchain")).resolve()
LIBS = Path(os.environ.get("PINEA_SYSROOT", SDK / "sysroot")).resolve()
OUT = PROJECT / "build/harness45"
TARGET = "aarch64-unknown-linux-gnu"
NAMES = (
    "gh_abi",
    "gh_new",
    "gh_current",
    "gh_begin",
    "gh_ack",
    "gh_status",
    "gh_cancel",
    "gh_free",
)


def compile_rust(dest, test):
    linker = TOOLCHAIN / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
    cmd = [
        TOOLCHAIN / "bin/rustc.exe",
        "--edition=2021",
        "--target",
        TARGET,
        "--sysroot",
        TOOLCHAIN,
        "--crate-name=go_harness",
        "--cfg",
        "harness_checks",
        "-C",
        "linker=" + str(linker),
        "-C",
        "linker-flavor=ld.lld",
        "-C",
        "opt-level=3",
        "-C",
        "codegen-units=1",
        "-C",
        "strip=symbols",
        "-C",
        "relocation-model=pic",
        "-L",
        "native=" + str(LIBS),
        "-C",
        "link-arg=-z",
        "-C",
        "link-arg=noexecstack",
        "-C",
        "link-arg=-z",
        "-C",
        "link-arg=now",
    ]
    if test:
        cmd += ["--test", "-C", "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1"]
        for obj in ("Scrt1.o", "crti.o", "crtn.o"):
            cmd += ["-C", "link-arg=" + str(LIBS / obj)]
    else:
        cmd += [
            "--crate-type=cdylib",
            "-C",
            "panic=abort",
            "-C",
            "lto=fat",
            "-C",
            "link-arg=-z",
            "-C",
            "link-arg=defs",
            "-C",
            "link-arg=-lc",
        ]
    subprocess.run([*cmd, ROOT / "lib.rs", "-o", dest], check=True)
    data = dest.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\x00":
        raise ValueError("Not an ARM64 ELF")
    if not test and any(name.encode() + b"\0" not in data for name in NAMES):
        raise ValueError("Missing harness export")
    print("ARM64", dest.name, len(data), "bytes", hashlib.sha256(data).hexdigest())


def build(check=False, tests=False):
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        folder = Path(tmp)
        names = ["libgo_harness.so"]
        if tests:
            names.append("harness-tests")
        for name in names:
            compile_rust(folder / name, name == "harness-tests")
        print("Rust compile-time grammar, receipt and timeout checks passed.")
        for name in names:
            if check:
                if (folder / name).read_bytes() != (OUT / name).read_bytes():
                    raise SystemExit(f"Stale artifact: {name}")
            else:
                os.replace(folder / name, OUT / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="compare the existing files without replacing them"
    )
    parser.add_argument(
        "--tests", action="store_true", help="build the ARM64 unit test executable too"
    )
    opts = parser.parse_args()
    build(opts.check, opts.tests)
