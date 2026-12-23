"""Build the native host and optional board-only tests with PineaSDK's toolchain."""

from pathlib import Path
import argparse, runpy, subprocess, tempfile

HERE = Path(__file__).resolve().parent
SDK = HERE.parent
conf = runpy.run_path(str(SDK / "build.py"))
tc, libs = conf["TOOLCHAIN"], conf["LIBS"]
DEFAULT = SDK / "build" / "host59"


def compile_host(test=False, *, studio=False, out=DEFAULT):
    out.mkdir(parents=True, exist_ok=True)
    dest = out / ("pinea-studio" if studio else "host_tests" if test else "libpinea_host59.so")
    args = [
        tc / "bin/rustc.exe",
        "--remap-path-prefix",
        str(conf["ROOT"]) + "=/pinea",
        "--edition=2021",
        "--target",
        conf["TARGET"],
        "--sysroot",
        tc,
        "--crate-name=pinea_host59",
        "-C",
        "linker=" + str(tc / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"),
        "-C",
        "linker-flavor=ld.lld",
        "-C",
        "opt-level=3",
        "-C",
        "strip=symbols",
        "-C",
        "codegen-units=1",
        "-C",
        "relocation-model=pic",
        "-L",
        "native=" + str(libs),
    ]
    for arg in ("-z", "noexecstack", "-z", "now", "-z", "relro", "-z", "defs"):
        args.extend(("-C", "link-arg=" + arg))
    if test or studio:
        args.extend(("--test",) if test else ("--cfg", "studio_client", "--crate-type=bin"))
        args.extend(("-C", "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1"))
        for obj in ("Scrt1.o", "crti.o", "crtn.o"):
            args.extend(("-C", "link-arg=" + str(libs / obj)))
    else:
        args.extend(("--crate-type=cdylib", "-C", "lto=thin"))
    subprocess.run([*args, HERE / "lib.rs", "-o", dest], check=True)
    raw = dest.read_bytes()
    assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00"
    if not test and not studio:
        assert all(
            b'ph_' + s + b'\0' in raw
            for s in (b'abi', b'open', b'load', b'close', b'event', b'frame', b'contact', b'wait')
        )
    print(dest.name, len(raw))
    return dest


def build_host(test, *, out=DEFAULT):
    result = [compile_host(out=out), compile_host(studio=True, out=out)]
    if test:
        result.append(compile_host(True, out=out))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    if options.check:
        with tempfile.TemporaryDirectory(prefix="pinea-host-") as tmp:
            for path in build_host(options.test, out=Path(tmp)):
                installed = DEFAULT / path.name
                if not installed.is_file() or installed.read_bytes() != path.read_bytes():
                    raise SystemExit("Missing or stale build artifact: " + str(installed))
            print("Verified Rust host artifacts")
    else:
        build_host(options.test)
