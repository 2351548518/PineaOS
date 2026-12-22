"""Cross-build the native gesture tests with PineaSDK's ARM64 linker."""

from pathlib import Path
import os
import subprocess

root = Path(__file__).resolve().parent
sdk = root.parents[2] / "frameworks/PineaSDK/build"
toolchain = Path(os.environ.get("PINEA_TOOLCHAIN", sdk / "toolchain"))
rust = toolchain / "bin/rustc.exe"
linker = toolchain / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
libs = Path(os.environ.get("PINEA_SYSROOT", sdk / "sysroot"))
args = [
    rust,
    "--edition=2021",
    "--target",
    "aarch64-unknown-linux-gnu",
    "--sysroot",
    toolchain,
    "-C",
    "linker=" + str(linker),
    "-C",
    "linker-flavor=ld.lld",
    "-C",
    "opt-level=2",
    "-C",
    "strip=symbols",
    "-L",
    "native=" + str(libs),
    "--test",
    "-C",
    "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1",
]
for n in ("Scrt1.o", "crti.o", "crtn.o"):
    args += ["-C", "link-arg=" + str(libs / n)]
(root.parent / "build").mkdir(exist_ok=True)
subprocess.run([*args, root / "blit.rs", "-o", root.parent / "build/test_window21"], check=True)
