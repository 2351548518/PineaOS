"""Build the Linux/AArch64 library with rustc and its bundled rust-lld."""

from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
CACHE = Path(
    os.environ.get(
        "PINEA_TOOLCHAIN", ROOT.parents[2] / "frameworks" / "PineaSDK" / "build" / "toolchain"
    )
)
TARGET = "aarch64-unknown-linux-gnu"
DEST = ROOT / "libpineadesk_blit.so"


def build(toolchain=None, host=False):
    exe = ".exe" if sys.platform == "win32" else ""
    if not host and not toolchain and (CACHE / "bin" / ("rustc" + exe)).is_file():
        toolchain = CACHE
    rustc = toolchain / "bin" / ("rustc" + exe) if toolchain else shutil.which("rustc")
    if not rustc:
        raise SystemExit("Rust compiler not found. Specify --toolchain or install rustc.")
    info = subprocess.check_output([rustc, "-vV"], text=True)
    triple = next(line[6:] for line in info.splitlines() if line.startswith("host: "))
    target = triple if host else TARGET
    root = toolchain or Path(
        subprocess.check_output([rustc, "--print", "sysroot"], text=True).strip()
    )
    libs = root / "lib" / "rustlib"
    if not (libs / target / "lib").is_dir():
        raise SystemExit(f"Missing rust-std for {target} in {root}")
    command = [
        rustc,
        "--edition=2021",
        "--target",
        target,
        "--sysroot",
        root,
        "--crate-type=cdylib",
        "-C",
        "panic=abort",
        "-C",
        "opt-level=3",
        "-C",
        "codegen-units=1",
        "-C",
        "strip=symbols",
        "-C",
        "relocation-model=pic",
    ]
    if target == TARGET:
        linker = libs / triple / "bin" / ("rust-lld" + exe)
        # Fat LTO also drops Rust's unused unwinding personality reference.
        command.extend(
            [
                "-C",
                "lto=fat",
                "-C",
                f"linker={linker}",
                "-C",
                "linker-flavor=ld.lld",
                "-C",
                "default-linker-libraries=no",
                "-C",
                "link-arg=-nostdlib",
                "-C",
                "link-arg=-z",
                "-C",
                "link-arg=noexecstack",
            ]
        )
        dest = DEST
    else:
        ext = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
        dest = ROOT / ("libpineadesk_blit_host" + ext)
    subprocess.run([*command, ROOT / "blit.rs", "-o", dest], check=True)
    if target == TARGET:
        check_elf(dest)
    print(f"{target}: {dest} ({dest.stat().st_size} bytes)")


def check_elf(path):
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01" or data[16:20] != b"\x03\x00\xb7\x00":
        raise ValueError("Expected a little-endian AArch64 shared object")
    if b"rust_eh_personality\0" in data:
        raise ValueError("Unexpected Rust unwinder reference in the library")
    for symbol in (
        b"pinea_blit_version",
        b"pinea_returning",
        b"pinea_paging",
        b"pinea_rgb_to_bgr",
        b"pinea_opening",
        b"pinea_paging_header",
        b"pinea_rgba_to_rgb",
        b"pinea_paging_layers",
    ):
        if symbol + b"\0" not in data:
            raise ValueError(f"Missing {symbol!r}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--toolchain", type=Path, help="Rust sysroot with bin/rustc and lib/rustlib"
    )
    parser.add_argument(
        "--host", action="store_true", help="Build a local test variant for this computer"
    )
    args = parser.parse_args()
    build(args.toolchain, args.host)
