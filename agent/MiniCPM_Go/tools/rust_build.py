"""Standalone Windows to ARM64 cross-build. Link the static lib with system g++ on the board."""

from pathlib import Path
import os
import argparse
import tempfile
import hashlib, shutil, subprocess, tarfile, urllib.request, concurrent.futures

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "build" / "toolchain"
TARGET = "aarch64-unknown-linux-gnu"
COMPONENTS = [
    (
        "rustc-1.100.1-x86_64-pc-windows-msvc",
        "rustc",
        "89d7f3846c892f5c025dfbb8b9a0291895cf51c80441b9e9e4a1139b7218ea6c",
    ),
    (
        "rust-std-1.100.1-" + TARGET,
        "rust-std-" + TARGET,
        "0d3133492cb063e54073458f05dc59d7ec05a944f6942f47854b6aef74b6ec26",
    ),
]


def stage(component):
    pkg, part, digest = component
    ready = CACHE / (part + ".ready")
    if ready.is_file() and ready.read_text() == digest:
        return
    arc = CACHE / (pkg + ".tar.xz")
    if not arc.exists() or hashlib.sha256(arc.read_bytes()).hexdigest() != digest:
        with (
            urllib.request.urlopen(
                "https://static.rust-lang.org/dist/2026-11-27/" + arc.name, timeout=90
            ) as r,
            arc.open("wb") as f,
        ):
            shutil.copyfileobj(r, f)
    if hashlib.sha256(arc.read_bytes()).hexdigest() != digest:
        raise ValueError(pkg + " checksum failed")
    prefix = pkg + "/" + part + "/"
    with tarfile.open(arc, "r:xz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            rel = member.name[len(prefix) :]
            if not rel.startswith(("bin/", "lib/")):
                continue
            dest = (CACHE / rel).resolve()
            if not dest.is_relative_to(CACHE):
                raise ValueError("invalid member")
            dest.parent.mkdir(exist_ok=True, parents=True)
            with tar.extractfile(member) as src, dest.open("wb") as f:
                shutil.copyfileobj(src, f)
    ready.write_text(digest)
    print("Verified", pkg, flush=True)


def compile_runtime(rust, tests):
    """Build production and test binaries from the same workspace sources."""
    rustc = rust / "bin/rustc.exe"
    subprocess.run([rustc, "--version"], check=True)
    out = ROOT / "build"
    out.mkdir(exist_ok=True)
    sdk = ROOT.parents[1] / "frameworks/PineaSDK/build"
    sysroot = Path(os.environ.get("PINEA_SYSROOT") or sdk / "sysroot").resolve()
    common = [
        rustc,
        "--edition=2021",
        "--target",
        TARGET,
        "--sysroot",
        rust,
        "--remap-path-prefix",
        str(ROOT.parents[1]) + "=/pinea",
        "-C",
        "codegen-units=1",
    ]
    production = ["-C", "opt-level=s", "-C", "panic=abort"]
    dispatch = ROOT / "native/crates/dispatch/src/lib.rs"
    runtime = ROOT / "native/crates/agent-runtime/src/lib.rs"
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        tmp = Path(scratch)
        dep = tmp / "libgo_dispatch.rlib"
        dep_args = ["--extern", "go_dispatch=" + str(dep)]
        base = [*common, "--crate-type=rlib", "--crate-name=go_dispatch", dispatch, "-o", dep]
        subprocess.run([*base, *production, "-C", "embed-bitcode=yes"], check=True)
        subprocess.run(
            [
                *common,
                *production,
                *dep_args,
                "--crate-name=go_runtime",
                "--crate-type=staticlib",
                "-C",
                "lto=fat",
                runtime,
                "-o",
                tmp / "libruntime.a",
            ],
            check=True,
        )
        if tests:
            # The test harness unwinds. Use a distinct build of the scheduler.
            subprocess.run(base, check=True)
            linker = rust / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
            flags = [
                "--test",
                "-C",
                "opt-level=2",
                "-C",
                "linker=" + str(linker),
                "-C",
                "strip=symbols",
                "-C",
                "linker-flavor=ld.lld",
                "-L",
                "native=" + str(sysroot),
                "-C",
                "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1",
            ]
            for obj in ("Scrt1.o", "crti.o", "crtn.o"):
                flags += ["-C", "link-arg=" + str(sysroot / obj)]
            for crate, src, deps in (("dispatch", dispatch, []), ("runtime", runtime, dep_args)):
                name = "rust_" + crate
                subprocess.run(
                    [*common, *flags, *deps, "--crate-name", name, src, "-o", tmp / name],
                    check=True,
                )
                raw = (tmp / name).read_bytes()
                if raw[:6] != b"\x7fELF\x02\x01" or raw[18:20] != b"\xb7\x00":
                    raise ValueError("Expected an ARM64 test binary")
            (out / "env70").mkdir(exist_ok=True)
            for name in ("rust_dispatch", "rust_runtime"):
                os.replace(tmp / name, out / "env70" / name)
        raw = (tmp / "libruntime.a").read_bytes()
        if not raw.startswith(b"!<arch>\n") or b"go_run" not in raw:
            raise ValueError("Runtime library missing go_run")
        os.replace(tmp / "libruntime.a", out / "libruntime.a")
        print("libruntime.a", len(raw), hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Never download a toolchain")
    parser.add_argument(
        "--tests", action="store_true", help="Build ARM64 runtime and dispatch tests"
    )
    opts = parser.parse_args()
    shared = ROOT.parents[1] / "frameworks/PineaSDK/build/toolchain"
    rust = Path(os.environ.get("PINEA_TOOLCHAIN") or shared).resolve()
    if not os.environ.get("PINEA_TOOLCHAIN") and not (rust / "bin/rustc.exe").is_file():
        if not opts.offline:
            CACHE.mkdir(parents=True, exist_ok=True)
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                list(pool.map(stage, COMPONENTS))
        rust = CACHE
    if not (rust / "bin/rustc.exe").is_file():
        parser.error("Missing local Rust compiler. Set PINEA_TOOLCHAIN.")
    compile_runtime(rust, opts.tests)
