"""Windows to ARM64 Linux. Link only against the selected board sysroot."""

from pathlib import Path
import os
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "frameworks/PineaSDK/build"
TARGET = "aarch64-unknown-linux-gnu"


def build():
    toolchain = Path(os.getenv("PINEA_TOOLCHAIN", SDK / "toolchain")).resolve()
    lib = Path(os.getenv("PINEA_SYSROOT", SDK / "sysroot")).resolve()
    linker = toolchain / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
    for name in ["Scrt1.o", "crti.o", "crtn.o", "libc.so"]:
        if not (lib / name).is_file():
            raise SystemExit(f"Invalid PINEA_SYSROOT, missing {name}")
    if not linker.is_file():
        raise SystemExit("PINEA_TOOLCHAIN must contain Windows Rust and the ARM64 target")
    env = os.environ.copy()
    env["PATH"] = str(toolchain / "bin") + os.pathsep + env["PATH"]
    flags = [
        "--remap-path-prefix=" + str(ROOT) + "=/pinea",
        "-Clinker=" + str(linker),
        "-Clinker-flavor=ld.lld",
        "-Lnative=" + str(lib),
        "-Clink-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1",
        *["-Clink-arg=" + str(lib / name) for name in ["Scrt1.o", "crti.o", "crtn.o"]],
        "-Clink-arg=-z",
        "-Clink-arg=relro",
        "-Clink-arg=-z",
        "-Clink-arg=now",
        "-Clink-arg=-z",
        "-Clink-arg=noexecstack",
    ]
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    dest = ROOT / "services/target"
    subprocess.run(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--release",
            "--workspace",
            "--target",
            TARGET,
            "--target-dir",
            dest,
        ],
        cwd=ROOT / "services",
        env=env,
        check=True,
    )
    subprocess.run(
        [
            toolchain / "bin/rustc.exe",
            "--test",
            "--edition=2021",
            "--target",
            TARGET,
            *flags,
            "-Cstrip=symbols",
            "-O",
            "runtime/src/lib.rs",
            "-o",
            dest / "lease-tests",
        ],
        cwd=ROOT / "services",
        env=env,
        check=True,
    )


if __name__ == "__main__":
    build()
