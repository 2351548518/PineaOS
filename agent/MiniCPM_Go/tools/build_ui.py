"""Cross-compile the Rust frontend against PineaSDK's local ARM64 sysroot."""

import argparse
import hashlib
import os
import runpy
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT.parents[1] / "frameworks/PineaSDK"
TOOL = Path(os.getenv("PINEA_TOOLCHAIN", SDK / "build/toolchain")).resolve()
LIB = Path(os.getenv("PINEA_SYSROOT", SDK / "build/sysroot")).resolve()
OUT = ROOT / "build/ui53"


def build(test):
    dest = OUT / ("ui53-tests" if test else "go-ui53")
    rust = TOOL / "bin/rustc.exe"
    linker = TOOL / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
    cmd = [
        rust,
        "--edition=2021",
        "--target",
        "aarch64-unknown-linux-gnu",
        "--sysroot",
        TOOL,
        "--crate-name",
        "go_ui53",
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
        "target-cpu=cortex-a53",
        "-C",
        "relocation-model=pic",
        "-L",
        "native=" + str(LIB),
        "-C",
        "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1",
    ]
    # Stable panic locations across checkout directories. No host paths in the shipped UI.
    cmd += ["--remap-path-prefix", str(ROOT.parents[1]) + "=/pinea"]
    for flag in ("relro", "now", "noexecstack"):
        cmd += ["-C", "link-arg=-z", "-C", "link-arg=" + flag]
    for obj in ("Scrt1.o", "crti.o", "crtn.o"):
        cmd += ["-C", "link-arg=" + str(LIB / obj)]
    if test:
        cmd += ["--test"]
    else:
        cmd += ["-C", "lto=thin", "-C", "panic=abort"]
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        stage = Path(tmp) / dest.name
        env = os.environ.copy()
        if test:
            cases = runpy.run_path(str(ROOT / "tests/qa_goals.py"))["CASES"]
            fixture = ROOT / "native/ui/tests/goals.txt"
            if fixture.read_text(encoding="utf8").splitlines() != [row["goal"] for row in cases]:
                raise ValueError(
                    "Stale frontend goal fixture, regenerate it from tests/qa_goals.py"
                )
        subprocess.run(cmd + [ROOT / "native/ui/main.rs", "-o", stage], check=True, env=env)
        raw = stage.read_bytes()
        assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00"
        assert b"libpython" not in raw and b"Py_Initialize" not in raw
        os.replace(stage, dest)
        print(dest.name, len(raw), hashlib.sha256(raw).hexdigest(), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--test", action="store_true", help="also build board unit tests")
    args = p.parse_args()
    build(False)
    if args.test:
        build(True)
